"""用 LLM 生成视频发布信息（标题 / 简介 / 标签）。

针对 B站 / 抖音发布场景：标题要有钩子、简介要含歌单、标签要含热门词。
复用 agent/llm_client.py 的 LLMClient（OpenAI 兼容接口，默认智谱 GLM）。
"""
from __future__ import annotations

import json
import random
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

你会收到一个混剪视频的歌单（歌名 / 歌手 / 风格 / 歌单风格汇总），以及本次指定的「标题创作方向」。请输出：

- title：视频标题，30 字以内。按用户消息指定的创作方向来写：开头要有钩子，再点出歌单最大亮点（风格 / 语言 / 歌手阵容），可埋一个悬念。结尾最多 1 个 emoji。不要夸张到「震惊体」。
  语言要贴合歌单：日语歌单用"日系/治愈/城市漫游/Jpop"类词，欧美用"欧美神仙嗓"，华语用"华语经典/国风/回忆杀"。
- description：视频简介，80~150 字。开头一句话概括整体氛围，中间列出收录歌曲（用「·」或换行分隔），结尾加一句互动引导（如"评论区聊聊你最喜欢哪首"）。
- tags：5~10 个标签字符串，结合歌曲风格、语言、场景和平台热门音乐标签（如 日系/治愈/华语/流行/抖音热歌/翻唱/混剪 等）。

【标题硬性要求——机械式标题是严重错误】
以下都是不合格的机械标题，禁止输出：
× 《死ぬのがいいわ》等 9 首歌曲混剪
× 9 首歌曲混剪合集
× 音乐混剪视频

【原创性要求——与参考示例雷同是严重错误】
用户消息里的参考示例只用来体会「钩子 + 信息量」的写法：禁止照抄示例中的任何词语、句式或意象组合；禁止使用"开口跪""深夜emo""一秒入夏""越听越上头"这类被用滥的套路词；同一个方向也要写出和别人不一样的具体表达。

必须严格输出一个 JSON 对象，不要输出任何解释、前后缀或 markdown 代码块标记。格式：
{"title": "...", "description": "...", "tags": ["...", "..."]}"""


# ---- 标题多样性：每次调用随机抽「创作角度 + 灵感种子 + 参考示例」，避免多次生成千篇一律 ----

# 标题创作角度池：(名称, 给模型的写法指令)
TITLE_ANGLES = [
    ("悬念反差", "前半句渲染整体水准，后半句抛一个悬念（比如暗示某一位是隐藏王牌），让人想点进来找答案"),
    ("场景代入", "从一个具体场景切入：通勤路上、深夜赶稿、雨天窗边、健身、做饭、写作业……让听众对号入座"),
    ("情绪共鸣", "抓住歌单的整体情绪（emo、治愈、亢奋、怀念），用第一人称把这种心情说出来"),
    ("口语安利", "像跟朋友安利一样口语化、带点兴奋的语气，可以有'挖到宝了''不许还有人没听过'的劲头"),
    ("数字信息量", "把数字放在开头制造信息量：几首歌、几位歌手、连听多久不用切歌"),
    ("画面氛围", "用两三个意象词先营造画面，再点出歌单亮点，标题读起来有电影感"),
    ("提问钩子", "以一个问句开头，勾起好奇心和互动欲"),
    ("宣言挑衅", "带一点宣言/挑衅式口吻：'耳机音量请自觉拉满''循环一整天概不负责'这类口气"),
]

# 灵感种子词池：随机注入一个意象，引导每次围绕不同的画面展开
SEED_WORDS = [
    "晚风", "盛夏", "旧磁带", "霓虹", "梅雨季", "末班车", "天台", "海岸线",
    "深秋", "初雪", "午后阳光", "凌晨三点", "耳机分你一只", "切歌键失灵", "旧照片",
    "便利店的灯光", "放学路上", "旅行行李箱",
]

# 参考示例池：每次随机抽 2 个做格式参考（系统提示已明令禁止照抄）
EXAMPLE_TITLES = [
    "深夜写稿BGM已就位，第7首听着听着就停不下来了",
    "通勤路上的私藏歌单，全程不想按切歌键",
    "挖到一串宝藏嗓音，最后一首值得单曲循环",
    "雨天的窗边就该放这些歌，首首都能听一下午",
    "耳机分你一只，这9首陪我熬过了整个考试周",
    "音量请自觉拉满，副歌一响整层楼都在跟着哼",
    "半小时不重样的神仙串烧，第4首是隐藏王牌",
    "做完这份歌单天都亮了，每一首都是心头好",
    "谁懂啊，随机播放到第2首我就收藏了整个歌单",
    "这份串烧有点贪心，把两种风格缝得刚刚好",
]


def _pick_title_direction() -> tuple[str, str, str, list[str]]:
    """随机抽一个创作角度、一个灵感种子和 2 条参考示例。"""
    angle_name, angle_desc = random.choice(TITLE_ANGLES)
    seed = random.choice(SEED_WORDS)
    examples = random.sample(EXAMPLE_TITLES, k=2)
    return angle_name, angle_desc, seed, examples


def _build_user_message(
    project_name: str,
    songs: list[dict],
    angle_name: str = "",
    angle_desc: str = "",
    seed: str = "",
    examples: list[str] | None = None,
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
    # 本次随机指定的创作方向与灵感种子，保证多次生成的标题不重样
    if angle_name:
        lines.append(f"【本次标题创作方向】{angle_name}：{angle_desc}")
    if seed:
        lines.append(f"【灵感种子】标题可以（非必须）围绕「{seed}」这个意象展开画面感")
    if examples:
        lines.append("【参考示例】仅供体会「钩子+信息量」的写法，禁止照抄其中的词语、句式或意象：")
        lines.extend(f"· {ex}" for ex in examples)
    lines.append("")
    lines.append("请基于以上歌单和本次创作方向生成发布文案，标题必须遵守系统提示中的全部要求，"
                 "且不能和你见过的任何示例、以及常见模板句雷同。")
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

    angle_name, angle_desc, seed, examples = _pick_title_direction()
    user_msg = _build_user_message(
        project_name, songs,
        angle_name=angle_name, angle_desc=angle_desc, seed=seed, examples=examples,
    )
    try:
        raw = await client.chat_simple(
            SYSTEM_PROMPT, user_msg,
            temperature=0.95, max_tokens=1024,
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


# 兜底标题模板池：LLM 不可用时也保证多次生成的标题不重样
_FALLBACK_TEMPLATES = [
    "{n} 首{style}循环到底，这份混剪歌单有点东西",
    "连听 {n} 首{style}不切歌，一次收藏到位",
    "{n} 首{style}连播已装车，发车就不想下车了",
    "{n} 首{style}缝进一个视频，副歌一个接一个",
    "歌单一次听个够：{n} 首{style}精选串烧",
]


def _fallback(project_name: str, songs: list[dict], reason: str) -> PublishInfo:
    """LLM 不可用时的兜底文案，保证用户拿到一个可编辑的初始版本。"""
    titles = [_clean_song_title(s.get("title") or "?") for s in songs]
    styles = sorted({(s.get("style") or "").strip() for s in songs if (s.get("style") or "").strip()})
    n = len(titles)
    if n <= 1:
        title = f"《{titles[0] if titles else '音乐'}》音乐视频"
    else:
        style_word = "、".join(styles[:2]) if styles else "好歌"
        title = random.choice(_FALLBACK_TEMPLATES).format(n=n, style=style_word)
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
