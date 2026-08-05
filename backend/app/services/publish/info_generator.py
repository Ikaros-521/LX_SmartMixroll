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


SYSTEM_PROMPT = """你是一位资深的音乐短视频运营，擅长为 B站、抖音的音乐混剪视频撰写吸引点击的发布文案。

你会收到一个混排视频的歌单信息（歌名 / 歌手 / 风格）。请输出适合发布的：
- title：视频标题，30 字以内，要有吸引力、可带情感或场景词（如"深夜emo""华语经典""开口跪"），但不要标题党到夸张，不要用「震惊」类词。结尾可适当加 1 个 emoji。
- description：视频简介，80~150 字，开头一句话概括氛围，中间列出本次收录的歌曲（可用「·」或换行分隔），结尾可加一句互动引导。
- tags：5~10 个标签字符串，结合歌曲风格、歌手、场景、热门音乐标签（如 华语/流行/抖音热歌/翻唱/治愈 等）。

必须严格输出一个 JSON 对象，不要输出任何解释、前后缀或 markdown 代码块标记。格式：
{"title": "...", "description": "...", "tags": ["...", "..."]}"""


def _build_user_message(
    project_name: str,
    songs: list[dict],
) -> str:
    """构造给 LLM 的用户消息。songs 形如 [{"title":..., "artist":..., "style":...}]。"""
    lines = [f"混排项目名：{project_name or '未命名'}", f"共收录 {len(songs)} 首歌：", ""]
    for i, s in enumerate(songs, 1):
        title = s.get("title") or "未知"
        artist = s.get("artist") or "未知"
        style = s.get("style") or ""
        line = f"{i}. 《{title}》 - {artist}"
        if style:
            line += f"（{style}）"
        lines.append(line)
    lines.append("")
    lines.append("请基于以上歌单生成发布文案。")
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
            temperature=0.85, max_tokens=1024,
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


def _fallback(project_name: str, songs: list[dict], reason: str) -> PublishInfo:
    """LLM 不可用时的兜底文案，保证用户拿到一个可编辑的初始版本。"""
    titles = [s.get("title") or "?" for s in songs]
    if len(titles) == 1:
        title = f"《{titles[0]}》音乐视频"
        head = titles[0]
    else:
        head = titles[0] if titles else "音乐"
        title = f"{head} 等 {len(titles)} 首歌曲混剪"
    desc_lines = [f"本次收录 {len(titles)} 首："]
    for i, t in enumerate(titles[:20], 1):
        desc_lines.append(f"{i}. {t}")
    description = "\n".join(desc_lines)
    # 风格聚合标签
    styles = sorted({s.get("style") for s in songs if s.get("style")})
    tags = (styles[:3] + ["音乐", "混剪", "华语"])[:8]
    return PublishInfo(
        title=title[:80],
        description=description[:800],
        tags=tags,
        error=reason,
    )
