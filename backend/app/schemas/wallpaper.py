"""Wallpaper 相关 schema。"""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class WallpaperOut(ORMModel):
    id: Optional[str] = None
    source: str
    source_id: Optional[str] = None
    url: Optional[str] = None
    cover_url: Optional[str] = None
    local_path: Optional[str] = None
    duration: Optional[float] = None
    width: Optional[int] = None
    height: Optional[int] = None
    theme: Optional[str] = None
    tags: Optional[list[str]] = None
    status: str = "pending"
    error: Optional[str] = None


class WallpaperSearchRequest(BaseModel):
    keyword: str
    source: str = Field("pexels", description="素材源: pexels/pixabay")
    limit: int = Field(20, ge=1, le=50)
    theme: Optional[str] = None


class WallpaperFilter(BaseModel):
    keyword: Optional[str] = None
    source: Optional[str] = None
    theme: Optional[str] = None
    status: Optional[str] = None
    page: int = Field(1, ge=1)
    page_size: int = Field(20, ge=1, le=100)


class MaterialSearchPreviewRequest(BaseModel):
    """素材搜索预览（不写库）。"""
    keyword: str
    source: str = Field("pixabay", description="素材源: pixabay/pexels")
    media_type: str = Field("image", description="image / video")
    limit: int = Field(20, ge=1, le=50)
    orientation: Optional[str] = Field(
        None, description="all/horizontal/vertical（仅图片有效）"
    )


class MaterialMetaModel(BaseModel):
    """单条素材元数据（搜索结果 / 下载入参通用）。"""
    source: str = "pixabay"
    source_id: str
    media_type: str
    url: str
    cover_url: str = ""
    width: int = 0
    height: int = 0
    duration: Optional[float] = None
    tags: List[str] = Field(default_factory=list)
    theme: Optional[str] = None


class WallpaperUpdate(BaseModel):
    """编辑素材元数据（手动修正标签/分辨率/主题等）。"""
    theme: Optional[str] = None
    tags: Optional[list[str]] = None
    width: Optional[int] = None
    height: Optional[int] = None
    duration: Optional[float] = None


class MaterialDownloadBatchRequest(BaseModel):
    """批量下载勾选的素材（创建异步任务）。"""
    materials: List[MaterialMetaModel]
