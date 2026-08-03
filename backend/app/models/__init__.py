"""所有 ORM 模型。导入此包即可让 SQLAlchemy metadata 感知全部表。"""
from app.models.clip import Clip
from app.models.job import (
    JOB_CRAWL_SONG,
    JOB_CRAWL_WALLPAPER,
    JOB_PIPELINE,
    JOB_RENDER_CLIP,
    JOB_RENDER_MIX,
    STATUS_CANCELED,
    STATUS_FAILED,
    STATUS_INTERRUPTED,
    STATUS_PENDING,
    STATUS_RUNNING,
    STATUS_SUCCESS,
    Job,
)
from app.models.mix import MixItem, MixProject
from app.models.pipeline import Pipeline
from app.models.song import Song
from app.models.template import Template
from app.models.wallpaper import Wallpaper

__all__ = [
    "Song",
    "Wallpaper",
    "Template",
    "Clip",
    "MixProject",
    "MixItem",
    "Pipeline",
    "Job",
    "JOB_CRAWL_SONG",
    "JOB_CRAWL_WALLPAPER",
    "JOB_RENDER_CLIP",
    "JOB_RENDER_MIX",
    "JOB_PIPELINE",
    "STATUS_PENDING",
    "STATUS_RUNNING",
    "STATUS_SUCCESS",
    "STATUS_FAILED",
    "STATUS_INTERRUPTED",
    "STATUS_CANCELED",
]
