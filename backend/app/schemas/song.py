"""Song 相关 schema。"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class SongBase(ORMModel):
    source: str
    source_id: Optional[str] = None
    title: str
    artist: Optional[str] = None
    album: Optional[str] = None
    duration: Optional[float] = None
    cover_url: Optional[str] = None
    style: Optional[str] = None
    theme: Optional[str] = None
    heat: int = 0
    tags: Optional[list[str]] = None
    status: str = "pending"
    error: Optional[str] = None
    id: Optional[str] = None


class SongSearchRequest(BaseModel):
    """搜索/导入请求。"""
    keyword: str = Field(..., description="搜索关键词")
    source: str = Field("netease", description="音乐源: netease/ytdlp")
    limit: int = Field(20, ge=1, le=50)


class SongImportLocalRequest(BaseModel):
    """本地导入请求。"""
    file_path: str
    title: Optional[str] = None
    artist: Optional[str] = None
    style: Optional[str] = None
    theme: Optional[str] = None


class SongUpdate(BaseModel):
    """编辑歌曲元数据（含分类字段，供混排筛选用）。"""
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    style: Optional[str] = None
    theme: Optional[str] = None
    heat: Optional[int] = None
    tags: Optional[list[str]] = None


class SongFilter(BaseModel):
    """曲库筛选条件。"""
    keyword: Optional[str] = None
    source: Optional[str] = None
    artist: Optional[str] = None
    style: Optional[str] = None
    theme: Optional[str] = None
    status: Optional[str] = None
    order_by: str = Field("created_at", description="排序字段")
    desc: bool = True
    page: int = Field(1, ge=1)
    page_size: int = Field(20, ge=1, le=100)
