"""Pydantic schema 集合。"""
from app.schemas.common import Err, Ok, Page
from app.schemas.job import JobCreate, JobDetail, JobProgressEvent, JobSummary
from app.schemas.mix import (
    ClipOut,
    MixItemOut,
    MixItemReorder,
    MixProjectCreate,
    MixProjectOut,
    MixRule,
    RenderClipRequest,
)
from app.schemas.song import (
    NeteaseLoginRequest,
    SongBase,
    SongDownloadBatchRequest,
    SongFilter,
    SongImportLocalRequest,
    SongSearchPreviewRequest,
    SongSearchRequest,
    SongUpdate,
)
from app.schemas.template import TemplateCreate, TemplateOut, TemplateUpdate
from app.schemas.wallpaper import (
    MaterialDownloadBatchRequest,
    MaterialMetaModel,
    MaterialSearchPreviewRequest,
    WallpaperFilter,
    WallpaperOut,
    WallpaperSearchRequest,
    WallpaperUpdate,
)

__all__ = [
    "Ok",
    "Err",
    "Page",
    "JobCreate",
    "JobDetail",
    "JobSummary",
    "JobProgressEvent",
    "SongBase",
    "SongSearchRequest",
    "NeteaseLoginRequest",
    "SongSearchPreviewRequest",
    "SongDownloadBatchRequest",
    "SongImportLocalRequest",
    "SongUpdate",
    "SongFilter",
    "WallpaperOut",
    "WallpaperSearchRequest",
    "WallpaperFilter",
    "WallpaperUpdate",
    "MaterialMetaModel",
    "MaterialSearchPreviewRequest",
    "MaterialDownloadBatchRequest",
    "TemplateOut",
    "TemplateCreate",
    "TemplateUpdate",
    "ClipOut",
    "RenderClipRequest",
    "MixRule",
    "MixProjectCreate",
    "MixProjectOut",
    "MixItemOut",
    "MixItemReorder",
]
