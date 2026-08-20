"""Clip / Mix 相关 schema。"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


# ---------- Clip ----------
class ClipOut(ORMModel):
    id: Optional[str] = None
    song_id: str
    wallpaper_id: Optional[str] = None
    template_id: str
    ratio: str
    mode: str = "full"
    path: Optional[str] = None
    duration: Optional[float] = None
    width: Optional[int] = None
    height: Optional[int] = None
    thumbnail_path: Optional[str] = None
    status: str = "pending"
    error: Optional[str] = None


class RenderClipRequest(BaseModel):
    """提交单首合成任务。"""
    song_id: str
    wallpaper_id: Optional[str] = None  # 缺省由系统挑一个匹配主题的
    template_id: Optional[str] = None   # 缺省用默认模板
    ratio: str = Field("16:9", description="16:9 或 9:16")
    mode: str = Field("full", description="full 或 high_chorus")


# ---------- Mix ----------
class MixRule(BaseModel):
    """混排规则。"""
    # 筛选条件
    filter: dict[str, Any] = Field(
        default_factory=dict,
        description="按 source/artist/style/theme/tags/heat 等筛选",
    )
    # 排序: heat_desc / random / title_asc / custom
    sort: str = "heat_desc"
    # 自定义顺序：clip_id 列表（仅 sort=custom 时生效，覆盖排序）
    custom_order: Optional[list[str]] = None
    # 数量限制
    max_count: Optional[int] = Field(None, ge=1, le=200)
    max_total_duration: Optional[float] = Field(None, ge=10, description="秒")
    # 转场: none / fade / xfade
    transition: str = Field("xfade", description="none / fade / xfade")
    transition_duration: float = Field(0.5, ge=0, le=3, description="转场时长（秒）")
    # 筛选条件里的 ratio（可选，缺省用项目 ratio）
    ratio: Optional[str] = None
    # ---- 片头（封面作为视频开头的片头，与 services/mix/mixer.py 的 MixRule 保持一致）----
    intro_cover: bool = Field(True, description="是否在视频开头插入封面片头")
    intro_duration: float = Field(2.0, description="片头总时长（秒）")
    intro_fade_out: float = Field(0.4, description="片头结尾视频淡出时长（秒）")


class MixProjectCreate(BaseModel):
    name: str
    ratio: str = "16:9"
    rule: MixRule = Field(default_factory=MixRule)


class MixProjectOut(ORMModel):
    id: Optional[str] = None
    name: str
    ratio: str
    rule: Optional[dict[str, Any]] = None
    output_path: Optional[str] = None
    total_duration: Optional[float] = None
    clip_count: Optional[int] = None
    status: str = "draft"
    error: Optional[str] = None


class MixItemOut(ORMModel):
    id: Optional[str] = None
    project_id: str
    clip_id: str
    order: int
    transition: Optional[str] = None
    note: Optional[str] = None


class MixItemReorder(BaseModel):
    """手动调整混排顺序。"""
    items: list[dict[str, Any]] = Field(
        ..., description="[{item_id, order, transition?}]"
    )
