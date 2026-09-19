"""AI 自动选歌：按用户需求（数量 + 可选提示词）让 LLM 从本地曲库挑歌并编排。

用户只给「要几首」和一句选填的需求描述（如「深夜开车的日语 citypop」），
这里把曲库里拥有目标宽高比「已就绪」片段的歌曲喂给 LLM，
让它挑歌、编排播放顺序并起项目名，产出 custom_order 直接可用的 clip_id 序列。

可靠性三件套（对齐 name_generator 的风格，流程不中断）：
1. 候选只列「已就绪且宽高比匹配」的歌，LLM 选完再做交集校验；
2. LLM 选少了自动按热度补齐，选不了（不可用/输出不可解析）随机兜底；
3. 兜底结果同样可创建项目，warning 里说明原因，前端可提示。
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models import Clip, Song
from app.services.agent.llm_client import get_llm_client
from app.services.publish.info_generator import _extract_json

logger = get_logger(__name__)

# 喂给 LLM 的候选歌曲数上限（超出按热度截取，避免 prompt 过长）
MAX_CANDIDATES = 150

# LLM 挑选结果的 JSON 结构要求
SYSTEM_PROMPT = f"""你是一位音乐混剪策划，根据听众的需求从候选歌单里挑歌并编排播放顺序。

你会收到一份候选歌曲列表（每行带 id、歌名、歌手、风格、主题、热度）和用户的数量要求、
需求描述。请严格输出一个 JSON 对象，不要任何解释或 markdown 代码块标记：

{{"song_ids": ["候选列表中的id", ...], "mix_title": "项目名", "note": "一句话说明"}}

要求：
- song_ids 只能取自候选列表的 id，去重，数量等于用户要求数量（候选不足时给全部）。
- 顺序即播放顺序：第一首要抓耳，整体情绪有起伏，最后一首留印象。
- 贴合用户需求描述挑选；未提供需求时，兼顾风格多样性和热度自由编排。
- mix_title：10~20 个字，点出这份歌单的亮点，像人起的名字。
  禁止「XX合集」「N首歌曲混剪」式机械罗列，不要书名号、引号、emoji。
- note：用户需求与候选匹配度低、或数量没满足时，用一句话说明原因；否则留空字符串。"""


@dataclass
class AutoSelection:
    """AI 选歌结果。"""
    clip_ids: list[str] = field(default_factory=list)  # 有序，即播放顺序
    mix_title: str = ""                                # LLM 起的项目名（可能为空）
    note: str = ""                                     # LLM 的补充说明
    warning: Optional[str] = None                      # 非 None 表示走了兜底/有折扣


async def load_candidates(session: AsyncSession, ratio: str) -> list[dict]:
    """加载候选：所有拥有目标宽高比「已就绪」片段的歌，一首一条（该歌最早创建的匹配片段）。"""
    res = await session.execute(
        select(Clip, Song)
        .join(Song, Clip.song_id == Song.id)
        .where(Clip.status == "ready")
        .where(Clip.path.isnot(None))
        .where(Clip.ratio == ratio)
    )
    # 每首歌保留一个 clip（最早创建，保证稳定）
    seen: dict[str, tuple[Clip, Song]] = {}
    for clip, song in res.all():
        if song.id not in seen:
            seen[song.id] = (clip, song)

    candidates = [
        {
            "song_id": song.id,
            "clip_id": clip.id,
            "title": song.title,
            "artist": song.artist or "",
            "style": song.style or "",
            "theme": song.theme or "",
            "heat": song.heat or 0,
        }
        for clip, song in seen.values()
    ]
    # 按热度降序，截取上限（LLM 只需要一份足够多样的候选池）
    candidates.sort(key=lambda c: -c["heat"])
    return candidates[:MAX_CANDIDATES]


async def auto_select(
    session: AsyncSession,
    *,
    count: int,
    prompt: Optional[str],
    ratio: str,
) -> AutoSelection:
    """按数量 + 需求描述选歌。

    返回 AutoSelection；clip_ids 为空表示无候选（warning 说明原因）。
    """
    candidates = await load_candidates(session, ratio)
    if not candidates:
        return AutoSelection(
            clip_ids=[],
            warning=f"本地曲库没有 {ratio} 的已就绪片段，请先导入歌曲并合成片段",
        )
    if len(candidates) <= count:
        # 候选本来就不夠：直接全选（按热度序），不浪费一次 LLM 调用
        picked = [c["clip_id"] for c in candidates]
        return AutoSelection(
            clip_ids=picked,
            mix_title="",
            warning=f"曲库中只有 {len(candidates)} 首符合条件，已全部选中",
        )

    picked_ids: list[str] = []
    mix_title = ""
    note = ""

    client = get_llm_client()
    if client.available:
        try:
            picked_ids, mix_title, note, llm_warning = await _llm_select(
                client, candidates, count=count, prompt=prompt, ratio=ratio
            )
            warning = llm_warning
        except Exception as e:  # noqa: BLE001
            logger.warning("AI 自动选歌调用 LLM 失败: %s", e)
            picked_ids, warning = [], f"LLM 调用失败: {type(e).__name__}"
    else:
        warning = "LLM 未配置，已按热度随机挑选"

    if not picked_ids:
        # 兜底：随机挑 count 首（随机比固定热度更接近「帮你选」的体验）
        sample = random.sample(candidates, k=min(count, len(candidates)))
        picked_ids = [c["clip_id"] for c in sample]

    return AutoSelection(clip_ids=picked_ids, mix_title=mix_title, note=note, warning=warning)


async def _llm_select(
    client,
    candidates: list[dict],
    *,
    count: int,
    prompt: Optional[str],
    ratio: str,
) -> tuple[list[str], str, str, Optional[str]]:
    """调 LLM 选歌。返回 (有序 clip_id 列表, 项目名, note, warning)。"""
    valid_ids = {c["song_id"] for c in candidates}
    song_by_id = {c["song_id"]: c for c in candidates}
    lines = [
        f"要求数量：{count} 首（目标宽高比 {ratio}）",
        f"用户需求描述：{(prompt or '').strip() or '未提供，请兼顾风格多样性和热度自由编排一份好听的歌单'}",
        "",
        f"候选歌曲（共 {len(candidates)} 首，均已有就绪片段）：",
    ]
    for i, c in enumerate(candidates, 1):
        meta = [c["style"], c["theme"]]
        meta = [m for m in meta if m]
        suffix = f"（{' / '.join(meta)}，热度 {c['heat']}）" if meta else f"（热度 {c['heat']}）"
        lines.append(f"{i}. [id={c['song_id']}] 《{c['title']}》 - {c['artist'] or '未知'}{suffix}")

    raw = await client.chat(
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "\n".join(lines)},
        ],
        temperature=0.8,
        max_tokens=200 + count * 48,
        timeout=90.0,
    )
    data = _extract_json(raw.get("content") or "")
    if not isinstance(data, dict):
        return [], "", "", "LLM 输出无法解析，已随机挑选"

    # 校验：只接受候选里存在的 song_id，去重保序（直接持有候选，最后统一取 clip_id）
    raw_ids = data.get("song_ids") or []
    if isinstance(raw_ids, str):
        raw_ids = [raw_ids]
    picked_songs: list[dict] = []
    seen: set[str] = set()
    for sid in raw_ids:
        sid = str(sid).strip()
        if sid in valid_ids and sid not in seen:
            seen.add(sid)
            picked_songs.append(song_by_id[sid])

    mix_title = str(data.get("mix_title") or "").strip()[:60]
    note = str(data.get("note") or "").strip()

    warning: Optional[str] = None
    if len(picked_songs) < count and len(picked_songs) < len(candidates):
        # 选少了：按热度从未选候选里补齐到 count
        rest = [c for c in candidates if c["song_id"] not in seen]
        picked_songs.extend(rest[: count - len(picked_songs)])
        warning = f"AI 只选了 {len(seen)} 首，已按热度补齐"
    return [c["clip_id"] for c in picked_songs], mix_title, note, warning


def fallback_title(songs: list[dict]) -> str:
    """没有 LLM 项目名时的兜底项目名。"""
    n = len(songs)
    styles = sorted({(s.get("style") or "").strip() for s in songs if (s.get("style") or "").strip()})
    if styles:
        return f"AI 混剪 · {n}首{styles[0]}"[:60]
    return f"AI 混剪 · {n}首"
