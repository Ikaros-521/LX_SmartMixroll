"""Clip 路由：单首成品列表/详情/触发合成/删除。"""
from __future__ import annotations

import json
from typing import Any, Optional

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.api.deps import get_default_template
from app.models import Clip, Song, Wallpaper
from app.models.job import JOB_RENDER_CLIP
from app.schemas import Ok, RenderClipRequest
from app.tasks import task_manager

router = APIRouter(prefix="/clips", tags=["clips"])


def _serialize(c: Clip) -> dict[str, Any]:
    return {
        "id": c.id,
        "song_id": c.song_id,
        "wallpaper_id": c.wallpaper_id,
        "template_id": c.template_id,
        "ratio": c.ratio,
        "mode": c.mode,
        "path": c.path,
        "duration": c.duration,
        "width": c.width,
        "height": c.height,
        "thumbnail_path": c.thumbnail_path,
        "status": c.status,
        "error": c.error,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "song": {
            "id": c.song.id,
            "title": c.song.title,
            "artist": c.song.artist,
        } if c.song else None,
    }


@router.get("")
async def list_clips(
    song_id: Optional[str] = None,
    ratio: Optional[str] = None,
    status: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(DbSession),
):
    q = select(Clip)
    cq = select(sa.func.count(Clip.id))
    if song_id:
        q, cq = q.where(Clip.song_id == song_id), cq.where(Clip.song_id == song_id)
    if ratio:
        q, cq = q.where(Clip.ratio == ratio), cq.where(Clip.ratio == ratio)
    if status:
        q, cq = q.where(Clip.status == status), cq.where(Clip.status == status)

    total = (await session.execute(cq)).scalar() or 0
    q = q.order_by(Clip.created_at.desc()).limit(page_size).offset((page - 1) * page_size)
    items = (await session.execute(q)).scalars().all()
    return {
        "items": [_serialize(c) for c in items],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/{clip_id}")
async def get_clip(clip_id: str, session: AsyncSession = Depends(DbSession)) -> dict:
    c = await session.get(Clip, clip_id)
    if not c:
        raise HTTPException(404, "片段不存在")
    return _serialize(c)


@router.post("/render")
async def trigger_render(
    body: RenderClipRequest, session: AsyncSession = Depends(DbSession)
) -> dict:
    """触发单首合成任务。"""
    song = await session.get(Song, body.song_id)
    if not song:
        raise HTTPException(404, "歌曲不存在")
    if song.status != "ready":
        raise HTTPException(400, f"歌曲未就绪 (status={song.status})")

    template_id = body.template_id
    if not template_id:
        t = await get_default_template(session)
        template_id = t.id if t else None
    if not template_id:
        raise HTTPException(400, "未指定模板且无默认模板")

    # 预创建 Clip 记录
    clip = Clip(
        song_id=body.song_id,
        wallpaper_id=body.wallpaper_id,
        template_id=template_id,
        ratio=body.ratio,
        mode=body.mode,
        status="pending",
    )
    session.add(clip)
    await session.commit()

    job_id = await task_manager.submit(
        JOB_RENDER_CLIP,
        {
            "song_id": body.song_id,
            "wallpaper_id": body.wallpaper_id,
            "template_id": template_id,
            "clip_id": clip.id,
            "ratio": body.ratio,
            "mode": body.mode,
        },
    )
    return {"job_id": job_id, "clip_id": clip.id, "ok": True}


@router.delete("/{clip_id}", response_model=Ok)
async def delete_clip(clip_id: str, session: AsyncSession = Depends(DbSession)) -> Ok:
    c = await session.get(Clip, clip_id)
    if not c:
        raise HTTPException(404, "片段不存在")
    await session.delete(c)
    await session.commit()
    return Ok(message="已删除")
