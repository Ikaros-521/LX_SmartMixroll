"""用 LLM 生成视频发布信息（标题 / 简介 / 标签）。

针对 B站 / 抖音发布场景：标题要有钩子、简介要含歌单、标签要含热门词。
复用 agent/llm_client.py 的 LLMClient（OpenAI 兼容接口，默认智谱 GLM）。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional

from app.core.config import settings
from app.core.logging import get_logger
from app.services.agent.llm_client import get_llm_client

logger = get_logger(__name__)


@dataclass
class PublishInfo:
    title: str = ""
    description: str = ""
    tags: list[str] = field(default_factory=list)
    error: Optional[str] = None  # 非 None 表示生成失败，给出原因


SYSTEM_PROMPT = """你是一位资深的音乐短视频运营，为 B站、抖音的音乐混剪视频撰写高点击率的发布文案。

你会收到一个混剪视频的歌单（歌名 / 歌手 / 风格 / 歌单风格汇总）。请输出：

- title：视频标题，30 字以内。写法：情绪钩子或场景词打头（如"开口跪""深夜emo""一秒入夏"），再点出歌单最大亮点（风格 / 语言 / 歌手阵容），可埋一个悬念（如"第 N 首直接封神"）。结尾最多 1 个 emoji。不要夸张到「震惊体」。
  语言要贴合歌单：日语歌单用"日系/治愈/城市漫游/Jpop"类词，欧美用"欧美神仙嗓"，华语用"华语经典/国风/回忆杀"。
- description：视频简介，80~150 字。开头一句话概括整体氛围，中间列出收录歌曲（用「·」或换行分隔），结尾加一句互动引导（如"评论区聊聊你最喜欢哪首"）。
- tags：5~10 个标签字符串，结合歌曲风格、语言、场景和平台热门音乐标签（如 日系/治愈/华语/流行/抖音热歌/翻唱/混剪 等）。

【标题硬性要求——罗列式标题是严重错误】
以下都是不合格的机械标题，禁止输出：
× 《死ぬのがいいわ》等 9 首歌曲混剪
× 9 首歌曲混剪合集
× 音乐混剪视频
正确示例（钩子在前、有信息量）：
√ 深夜循环的9首日系治愈，第3首直接开口跪 🌙
√ 一口气听完9位神仙嗓音，最后一首封神！
√ 全是开口跪的华语名场面，越听越上头

必须严格输出一个 JSON 对象，不要输出任何解释、前后缀或 markdown 代码块标记。格式：
{"title": "...", "description": "...", "tags": ["...", "..."]}"""


def _build_user_message(
    project_name: str,
    songs: list[dict],
) -> str:
    """构造给 LLM 的用户消息。songs 形如 [{"title":..., "artist":..., "style":...}]。"""
    lines = [f"混剪项目名：{project_name or '未命名'}", f"共收录 {len(songs)} 首歌：", ""]
    for i, s in enumerate(songs, 1):
        title = s.get("title") or "未知"
        artist = s.get("artist") or "未知"
        style = s.get("style") or ""
        line = f"{i}. 《{title}》 - {artist}"
        if style:
            line += f"（{style}）"
        lines.append(line)
    lines.append("")
    # 风格汇总帮助模型快速把握歌单定位，起更贴合的标题
    styles = sorted({(s.get("style") or "").strip() for s in songs if (s.get("style") or "").strip()})
    if styles:
        lines.append(f"歌单风格汇总：{'、'.join(styles)}")
    lines.append("")
    lines.append("请基于以上歌单生成发布文案，标题必须遵守系统提示中的全部要求。")
    return "\n".join(lines)


def _extract_json(text: str) -> Optional[dict]:
    """从 LLM 输出里抠出 JSON 对象（容忍前后多余文字 / ```代码块）。"""
    if not text:
        return None
    # 去掉 markdown 代码块围栏
    cleaned = re.sub(r"```(?:json)?", "", text, flags=re.IGNORECASE).strip()
    # 直接解析
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    # 兜底：抓第一个 {...}
    m = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
    return None


def _normalize(d: dict) -> dict:
    """规整 LLM 输出字段。"""
    title = str(d.get("title") or "").strip()
    description = str(d.get("description") or "").strip()
    tags_raw = d.get("tags") or []
    if isinstance(tags_raw, str):
        tags_raw = [t.strip() for t in tags_raw.replace("，", ",").split(",")]
    tags = [str(t).strip() for t in tags_raw if str(t).strip()]
    # 限制长度，避免异常长输入
    return {
        "title": title[:80],
        "description": description[:800],
        "tags": tags[:12],
    }


async def generate_publish_info(
    project_name: str,
    songs: list[dict],
) -> PublishInfo:
    """生成发布信息。

    songs: [{"title", "artist", "style"}] 列表
    返回 PublishInfo；若 LLM 未配置或调用失败，返回带 error 的降级结果。
    """
    if not settings.LLM_API_KEY and not getattr(settings, "AGENT_LLM_API_KEY", None):
        # 未配置 key：返回一个可用的占位结果，让流程不中断
        return _fallback(project_name, songs, "LLM API Key 未配置")

    client = get_llm_client()
    if not client.available:
        return _fallback(project_name, songs, "LLM 不可用")

    user_msg = _build_user_message(project_name, songs)
    try:
        raw = await client.chat_simple(
            SYSTEM_PROMPT, user_msg,
            temperature=0.7, max_tokens=1024,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("生成发布信息调用 LLM 失败: %s", e)
        return _fallback(project_name, songs, f"LLM 调用失败: {type(e).__name__}")

    data = _extract_json(raw)
    if not data:
        logger.warning("无法解析 LLM 输出为 JSON: %s", (raw or "")[:200])
        return _fallback(project_name, songs, "LLM 输出无法解析")

    norm = _normalize(data)
    return PublishInfo(
        title=norm["title"],
        description=norm["description"],
        tags=norm["tags"],
    )


# 歌名末尾的括号后缀，如 "(Live at Tiny Desk)" "- Live版"
_PAREN_SUFFIX = re.compile(r"\s*[-－]?\s*[\(（\[【].*?[\)）\]】]\s*$")
# 日文假名（平假名 + 片假名）
_JP_CHARS = re.compile(r"[\u3040-\u30ff]")


def _clean_song_title(t: str) -> str:
    """去掉歌名末尾的版本/现场后缀，让标题更干净。"""
    cleaned = _PAREN_SUFFIX.sub("", t).strip()
    return cleaned or t


def _fallback(project_name: str, songs: list[dict], reason: str) -> PublishInfo:
    """LLM 不可用时的兜底文案，保证用户拿到一个可编辑的初始版本。"""
    titles = [_clean_song_title(s.get("title") or "?") for s in songs]
    styles = sorted({(s.get("style") or "").strip() for s in songs if (s.get("style") or "").strip()})
    n = len(titles)
    if n <= 1:
        title = f"《{titles[0] if titles else '音乐'}》音乐视频"
    else:
        style_word = "、".join(styles[:2]) if styles else "神仙歌曲"
        title = f"{n} 首{style_word}连播 | 越听越上头的混剪合集"
    desc_lines = [f"本次收录 {n} 首："]
    for i, t in enumerate(titles[:20], 1):
        desc_lines.append(f"{i}. {t}")
    description = "\n".join(desc_lines)
    # 按歌单语言适配基础标签（日语歌单不给"华语"）
    all_names = " ".join(titles)
    if _JP_CHARS.search(all_names):
        base_tags = ["日语歌", "日系", "治愈", "音乐"]
    else:
        base_tags = ["音乐", "混剪", "华语"]
    tags = (styles[:3] + base_tags)[:8]
    # 去重且保持顺序
    seen: set[str] = set()
    tags = [t for t in tags if not (t in seen or seen.add(t))]
    return PublishInfo(
        title=title[:80],
        description=description[:800],
        tags=tags,
        error=reason,
    )
