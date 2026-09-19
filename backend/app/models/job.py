"""Job 模型：异步任务记录（爬取/合成/混排）。

TaskManager 在内存中调度 asyncio.Task，同时把状态写到这里，
以便前端轮询或 SSE 推送，以及重启后恢复。
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import DateTime, Float, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, PKMixin, TimestampMixin


# 任务类型
JOB_CRAWL_SONG = "crawl_song"
JOB_DOWNLOAD_SONGS = "download_songs"
JOB_CRAWL_WALLPAPER = "crawl_wallpaper"
JOB_DOWNLOAD_WALLPAPERS = "download_wallpapers"
JOB_RENDER_CLIP = "render_clip"
JOB_RENDER_MIX = "render_mix"
JOB_LLM_AUTO_MIX = "llm_auto_mix"  # AI 自动选歌 + 建项目（可选自动合成）
JOB_PIPELINE = "pipeline"
JOB_AGENT = "agent"
JOB_GENERATE_PUBLISH_INFO = "generate_publish_info"
JOB_GENERATE_COVER = "generate_cover"
JOB_PUBLISH = "publish"

# 状态
STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_SUCCESS = "success"
STATUS_FAILED = "failed"
STATUS_INTERRUPTED = "interrupted"  # 重启时发现的"假死"任务
STATUS_CANCELED = "canceled"


class Job(Base, PKMixin, TimestampMixin):
    __tablename__ = "jobs"

    type: Mapped[str] = mapped_column(String(32), index=True)  # 见 JOB_* 常量
    status: Mapped[str] = mapped_column(
        String(16), default=STATUS_PENDING, index=True
    )

    progress: Mapped[float] = mapped_column(Float, default=0.0)  # 0~1
    message: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # 输入输出，JSON 字符串
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)

    def summary(self) -> dict[str, Any]:
        """轻量摘要，供列表/SSE 使用。"""
        return {
            "id": self.id,
            "type": self.type,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "error": self.error,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }
