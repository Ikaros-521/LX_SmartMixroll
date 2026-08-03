"""Wallpaper 相关 schema。"""
from __future__ import annotations

from typing import Optional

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
    source: str = Field("pexels", description="壁纸源: pexels/pixabay")
    limit: int = Field(20, ge=1, le=50)
    theme: Optional[str] = None


class WallpaperFilter(BaseModel):
    keyword: Optional[str] = None
    source: Optional[str] = None
    theme: Optional[str] = None
    status: Optional[str] = None
    page: int = Field(1, ge=1)
    page_size: int = Field(20, ge=1, le=100)
