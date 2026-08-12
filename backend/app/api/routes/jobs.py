"""任务相关路由：列表 / 详情 / 取消 / 手动触发 / SSE。"""
from __future__ import annotations

import asyncio
import json
from typing import Optional

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.models import Job
from app.schemas import Ok
from app.schemas.job import JobCreate, JobDetail, JobSummary
from app.tasks import task_manager

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _to_summary(job: Job) -> dict:
    result = None
    if job.result_json:
        try:
            result = json.loads(job.result_json)
        except (ValueError, TypeError):
            result = None
    return {
        "id": job.id,
        "type": job.type,
        "status": job.status,
        "progress": job.progress,
        "message": job.message,
        "error": job.error,
        "result": result,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


@router.get("", response_model=dict)
async def list_jobs(
    status: Optional[str] = None,
    job_type: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(DbSession),
):
    """任务列表。"""
    q = select(Job)
    if status:
        q = q.where(Job.status == status)
    if job_type:
        q = q.where(Job.type == job_type)
    q = q.order_by(Job.created_at.desc()).limit(page_size).offset((page - 1) * page_size)

    res = await session.execute(q)
    jobs = res.scalars().all()

    # 计数
    cq = select(sa.func.count(Job.id))
    if status:
        cq = cq.where(Job.status == status)
    if job_type:
        cq = cq.where(Job.type == job_type)
    total = (await session.execute(cq)).scalar() or 0

    return {
        "items": [_to_summary(j) for j in jobs],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/{job_id}")
async def get_job(job_id: str, session: AsyncSession = Depends(DbSession)) -> dict:
    job = await session.get(Job, job_id)
    if not job:
        raise HTTPException(404, "任务不存在")
    payload = json.loads(job.payload_json) if job.payload_json else None
    result = json.loads(job.result_json) if job.result_json else None
    return {
        **_to_summary(job),
        "payload": payload,
        "result": result,
    }


@router.post("", response_model=dict)
async def create_job(body: JobCreate) -> dict:
    """手动触发任务（开发/调试入口）。

    生产场景应通过 songs/wallpapers/clips/mix 各自的专用接口触发，
    它们内部调 task_manager.submit。
    """
    try:
        job_id = await task_manager.submit(body.type, body.payload)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"job_id": job_id, "ok": True}


@router.post("/{job_id}/cancel", response_model=Ok)
async def cancel_job(job_id: str) -> Ok:
    ok = await task_manager.cancel(job_id)
    return Ok(ok=ok, message="已发送取消" if ok else "任务不在运行")


@router.get("/stream/events")
async def sse_events():
    """SSE 端点：实时推送任务进度。

    前端用 EventSource 订阅。事件格式:
      data: {"job_id":..., "status":..., "progress":..., "message":...}
    """
    queue = await task_manager.subscribe()

    async def event_gen():
        try:
            # 连接建立先发个心跳
            yield ": connected\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"  # keep-alive
        except asyncio.CancelledError:
            raise
        finally:
            task_manager.unsubscribe(queue)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
