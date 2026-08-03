"""Job / 任务相关 schema。"""
from __future__ import annotations

import datetime as dt
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class JobSummary(ORMModel):
    id: str
    type: str
    status: str
    progress: float
    message: Optional[str] = None
    error: Optional[str] = None
    created_at: Optional[dt.datetime] = None
    started_at: Optional[dt.datetime] = None
    finished_at: Optional[dt.datetime] = None


class JobDetail(JobSummary):
    payload: Optional[dict[str, Any]] = None
    result: Optional[dict[str, Any]] = None


class JobCreate(BaseModel):
    """手动触发任务（开发/调试用）。"""
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)


class JobProgressEvent(BaseModel):
    """SSE 推送的任务进度事件。"""
    job_id: str
    type: str
    status: str
    progress: float
    message: Optional[str] = None
