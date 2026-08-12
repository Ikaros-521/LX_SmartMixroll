"""所有 ORM 模型。导入此包即可让 SQLAlchemy metadata 感知全部表。"""
from app.models.agent import AgentMessage, AgentSession, VideoProgram
from app.models.app_settings import GLOBAL_SETTINGS_ID, AppSetting
from app.models.clip import Clip
from app.models.job import (
    JOB_AGENT,
    JOB_CRAWL_SONG,
    JOB_CRAWL_WALLPAPER,
    JOB_DOWNLOAD_WALLPAPERS,
    JOB_GENERATE_COVER,
    JOB_GENERATE_PUBLISH_INFO,
    JOB_PIPELINE,
    JOB_PUBLISH,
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
from app.models.publish import PublishAccount, PublishTask
from app.models.song import Song
from app.models.template import Template
from app.models.wallpaper import Wallpaper

__all__ = [
    "AgentMessage",
    "AgentSession",
    "VideoProgram",
    "GLOBAL_SETTINGS_ID",
    "AppSetting",
    "Song",
    "Wallpaper",
    "Template",
    "Clip",
    "MixProject",
    "MixItem",
    "PublishAccount",
    "PublishTask",
    "Pipeline",
    "Job",
    "JOB_AGENT",
    "JOB_CRAWL_SONG",
    "JOB_CRAWL_WALLPAPER",
    "JOB_DOWNLOAD_WALLPAPERS",
    "JOB_GENERATE_COVER",
    "JOB_GENERATE_PUBLISH_INFO",
    "JOB_RENDER_CLIP",
    "JOB_RENDER_MIX",
    "JOB_PIPELINE",
    "JOB_PUBLISH",
    "STATUS_PENDING",
    "STATUS_RUNNING",
    "STATUS_SUCCESS",
    "STATUS_FAILED",
    "STATUS_INTERRUPTED",
    "STATUS_CANCELED",
]
