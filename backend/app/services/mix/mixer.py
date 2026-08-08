"""混排引擎：把规则转成具体的片段序列。

输入 MixRule（筛选+排序+数量/时长上限），输出有序的 Clip 选择结果。

筛选维度（基于 Clip 关联的 Song）：
  - source / artist / style / theme / heat_min / tags
排序：
  - heat_desc / random / title_asc / custom（自定义顺序覆盖）
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Optional

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Clip, Song

# 转场类型
T_NONE = "none"
T_FADE = "fade"          # 简单淡入淡出（concat + 单段 fade）
T_XFADE = "xfade"        # 交叉淡化（重叠 transition 秒）


@dataclass
class MixRule:
    """混排规则（解析自 MixProject.rule_json）。"""
    # 筛选条件（空 dict 表示不筛）
    filter: dict[str, Any] = field(default_factory=dict)
    # 排序: heat_desc / random / title_asc / custom
    sort: str = "heat_desc"
    # 自定义 clip_id 顺序（仅 sort=custom 时生效）
    custom_order: Optional[list[str]] = None
    # 数量限制
    max_count: Optional[int] = None
    # 总时长上限（秒）
    max_total_duration: Optional[float] = None
    # 输出宽高比（仅筛选该 ratio 的 clip）
    ratio: Optional[str] = None
    # 转场
    transition: str = T_XFADE
    transition_duration: float = 0.5

    # ---- 片头（封面作为视频开头的片头）----
    # 是否在最终视频开头插入「封面片头」：render 时自动先生成封面，
    # 再合成一段封面静态展示 + 首段音频淡入的短片段前置。
    intro_cover: bool = True
    # 片头总时长（秒），默认 2 秒
    intro_duration: float = 2.0
    # 片头结尾视频淡出时长（秒），淡出后硬接第一个正片片段
    intro_fade_out: float = 0.4

    @classmethod
    def from_dict(cls, d: dict) -> "MixRule":
        return cls(
            filter=d.get("filter") or {},
            sort=d.get("sort", "heat_desc"),
            custom_order=d.get("custom_order"),
            max_count=d.get("max_count"),
            max_total_duration=d.get("max_total_duration"),
            ratio=d.get("ratio"),
            transition=d.get("transition", T_XFADE),
            transition_duration=d.get("transition_duration", 0.5),
            intro_cover=d.get("intro_cover", True),
            intro_duration=float(d.get("intro_duration", 2.0)),
            intro_fade_out=float(d.get("intro_fade_out", 0.4)),
        )


@dataclass
class SelectedClip:
    """混排选中的一个片段。"""
    clip: Clip
    song: Song
    order: int
    transition: str            # 与上一个片段的转场


async def select_clips(
    session: AsyncSession,
    rule: MixRule,
    *,
    seed: Optional[int] = None,
) -> list[SelectedClip]:
    """根据规则选出片段序列。

    返回按顺序排列的 SelectedClip 列表。空列表表示无匹配。
    """
    # 自定义顺序：直接按 custom_order 取指定 clip，校验 ratio 一致
    if rule.sort == "custom" and rule.custom_order:
        return await _select_custom(session, rule)

    # 构建查询：Clip join Song，只取 ready
    stmt = (
        select(Clip, Song)
        .join(Song, Clip.song_id == Song.id)
        .where(Clip.status == "ready")
        .where(Clip.path.isnot(None))
    )

    flt = rule.filter or {}
    if rule.ratio:
        stmt = stmt.where(Clip.ratio == rule.ratio)
    if flt.get("source"):
        stmt = stmt.where(Song.source == flt["source"])
    if flt.get("artist"):
        stmt = stmt.where(Song.artist == flt["artist"])
    if flt.get("style"):
        stmt = stmt.where(Song.style == flt["style"])
    if flt.get("theme"):
        stmt = stmt.where(Song.theme == flt["theme"])
    if flt.get("heat_min") is not None:
        stmt = stmt.where(Song.heat >= int(flt["heat_min"]))
    if flt.get("song_ids"):
        stmt = stmt.where(Clip.song_id.in_(flt["song_ids"]))
    # 直接指定 clip_ids（白名单）
    if flt.get("clip_ids"):
        stmt = stmt.where(Clip.id.in_(flt["clip_ids"]))

    # 一个歌曲只取一个片段（避免同歌多 ratio 重复）
    # 用子查询去重：每组 song_id 取最新一个 clip
    # SQLite 支持简单做法：取所有后在 Python 里去重
    res = await session.execute(stmt)
    rows = res.all()

    # 每个 song 保留一个 clip（优先取最早创建的，保证稳定）
    seen_songs: dict[str, tuple[Clip, Song]] = {}
    for clip, song in rows:
        if song.id not in seen_songs:
            seen_songs[song.id] = (clip, song)
    pairs = list(seen_songs.values())

    # 排序
    if rule.sort == "heat_desc":
        pairs.sort(key=lambda p: (-p[1].heat, p[1].title))
    elif rule.sort == "title_asc":
        pairs.sort(key=lambda p: (p[1].title or "", p[1].artist or ""))
    elif rule.sort == "random":
        rng = random.Random(seed)
        rng.shuffle(pairs)
    # custom 已在上面处理

    # 截断：先按 max_count
    if rule.max_count:
        pairs = pairs[: rule.max_count]

    # 再按 max_total_duration 截断
    if rule.max_total_duration:
        kept: list[tuple[Clip, Song]] = []
        total = 0.0
        for clip, song in pairs:
            d = clip.duration or 0
            if total + d > rule.max_total_duration:
                break
            kept.append((clip, song))
            total += d
        pairs = kept

    # 包装成 SelectedClip，转场配置（第一段无转场）
    result: list[SelectedClip] = []
    for i, (clip, song) in enumerate(pairs):
        result.append(SelectedClip(
            clip=clip, song=song, order=i,
            transition=rule.transition if i > 0 else T_NONE,
        ))
    return result


async def _select_custom(session: AsyncSession, rule: MixRule) -> list[SelectedClip]:
    """按 custom_order 指定的 clip_id 顺序选择。"""
    if not rule.custom_order:
        return []
    res = await session.execute(
        select(Clip, Song)
        .join(Song, Clip.song_id == Song.id)
        .where(Clip.id.in_(rule.custom_order))
        .where(Clip.status == "ready")
    )
    by_id: dict[str, tuple[Clip, Song]] = {c.id: (c, s) for c, s in res.all()}

    result: list[SelectedClip] = []
    for i, cid in enumerate(rule.custom_order):
        if cid in by_id:
            clip, song = by_id[cid]
            result.append(SelectedClip(
                clip=clip, song=song, order=i,
                transition=rule.transition if i > 0 else T_NONE,
            ))
    return result


def total_duration(selected: list[SelectedClip], transition_dur: float = 0.0) -> float:
    """计算总时长（考虑转场重叠）。"""
    if not selected:
        return 0.0
    total = sum(s.clip.duration or 0 for s in selected)
    # 有 n-1 个转场，每个重叠 transition_dur 秒
    n_transitions = sum(1 for s in selected if s.transition != T_NONE)
    return max(0.0, total - n_transitions * transition_dur)
