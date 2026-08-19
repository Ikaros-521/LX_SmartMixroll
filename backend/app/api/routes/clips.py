"""Clip 路由：单首成品列表/详情/触发合成/删除。"""
from __future__ import annotations

from typing import Any, Optional

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.api.deps import get_default_template
from app.models import Clip, Song, Template, Wallpaper
from app.models.job import JOB_RENDER_CLIP
from app.schemas import Ok, RenderClipRequest
from app.services.clip_lifecycle import (
    ACTION_CREATED_NEW,
    ACTION_REPLACED,
    ACTION_REUSE_BUSY,
    ACTION_REUSE_READY,
    delete_clip_files,
    prepare_clip_slot,
)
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
    keyword: Optional[str] = None,
    song_id: Optional[str] = None,
    ratio: Optional[str] = None,
    status: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(DbSession),
):
    q = select(Clip)
    cq = select(sa.func.count(Clip.id))
    if keyword:
        # 按歌曲标题/歌手模糊搜索（join 曲库）
        like = f"%{keyword}%"
        cond = sa.or_(Song.title.like(like), Song.artist.like(like))
        q, cq = (
            q.join(Song, Clip.song_id == Song.id).where(cond),
            cq.join(Song, Clip.song_id == Song.id).where(cond),
        )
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
    """触发单首合成任务。

    同曲子+同尺寸+同模式全局唯一：用户主动发起视为重新合成，
    会删除旧视频（含物理文件）再建新任务。返回中带 action 字段说明动作。
    """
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

    # 保证 (song, ratio, mode) 唯一：用户主动合成 → 强制重做（删旧建新）
    clip, action = await prepare_clip_slot(
        session,
        song_id=body.song_id,
        ratio=body.ratio,
        mode=body.mode,
        template_id=template_id,
        wallpaper_id=body.wallpaper_id,
        reuse_ready=False,
    )

    if action == ACTION_REUSE_BUSY:
        # 该规格已有进行中任务，无需再提交，前端可轮询现有任务进度
        return {
            "job_id": None, "clip_id": clip.id, "ok": True,
            "action": action, "message": "该规格已有进行中的合成任务",
        }

    # 关键：先提交当前事务，再 submit（后者会开新会话写 jobs 表）。
    # 若不 commit，两个写事务并发会让 SQLite 报 database is locked。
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
    return {"job_id": job_id, "clip_id": clip.id, "ok": True, "action": action}


@router.post("/render-batch")
async def trigger_render_batch(
    body: dict, session: AsyncSession = Depends(DbSession)
) -> dict:
    """批量合成：为多首歌各创建一个片段并提交合成任务。

    body:
      - song_ids: 歌曲ID列表
      - ratio: "16:9" / "9:16"（默认 16:9）
      - mode: "full" / "high_chorus"（默认 full）
      - skip_existing: 若该歌曲已有同 ratio+mode 的 ready 片段则跳过（默认 true）
      - template_id: 可选，指定模板（如日语模板）；缺省用默认模板

    返回 {created: [...], skipped: [...], job_ids: [...]}
    """
    from app.api.deps import get_default_template

    song_ids: list[str] = body.get("song_ids") or []
    ratio = body.get("ratio", "16:9")
    mode = body.get("mode", "full")
    skip_existing = body.get("skip_existing", True)
    template_id = body.get("template_id") or None

    if not song_ids:
        raise HTTPException(400, "song_ids 不能为空")
    if ratio not in ("16:9", "9:16"):
        raise HTTPException(400, "ratio 必须是 16:9 或 9:16")

    if template_id:
        tpl = await session.get(Template, template_id)
        if not tpl:
            raise HTTPException(404, "模板不存在")
    else:
        t = await get_default_template(session)
        template_id = t.id if t else None
        if not template_id:
            raise HTTPException(400, "无默认模板")

    created: list[dict] = []
    skipped: list[dict] = []
    job_ids: list[str] = []

    import random as _random
    from sqlalchemy import func as _func

    async def _random_wp_id() -> str | None:
        q = select(Wallpaper.id).where(
            Wallpaper.status == "ready", Wallpaper.local_path.isnot(None),
        )
        total = (await session.execute(
            select(_func.count()).select_from(q.subquery())
        )).scalar() or 0
        if total <= 0:
            return None
        off = _random.randint(0, total - 1)
        return (await session.execute(q.offset(off).limit(1))).scalar_one_or_none()

    for sid in song_ids:
        song = await session.get(Song, sid)
        if not song:
            skipped.append({"song_id": sid, "reason": "歌曲不存在"})
            continue
        if song.status != "ready":
            skipped.append({"song_id": sid, "reason": f"歌曲未就绪({song.status})"})
            continue

        wp_id = await _random_wp_id()
        clip, action = await prepare_clip_slot(
            session,
            song_id=sid,
            ratio=ratio,
            mode=mode,
            template_id=template_id,
            wallpaper_id=wp_id,
            reuse_ready=skip_existing,
        )
        await session.commit()
        await session.refresh(clip)

        if action == ACTION_REUSE_READY:
            skipped.append({
                "song_id": sid, "reason": "已有同规格片段",
                "clip_id": clip.id,
            })
            continue
        if action == ACTION_REUSE_BUSY:
            skipped.append({
                "song_id": sid, "reason": "该规格已有进行中任务",
                "clip_id": clip.id,
            })
            continue

        job_id = await task_manager.submit(
            JOB_RENDER_CLIP,
            {
                "song_id": sid,
                "wallpaper_id": wp_id,
                "template_id": template_id,
                "clip_id": clip.id,
                "ratio": ratio,
                "mode": mode,
            },
        )
        job_ids.append(job_id)
        created.append({"song_id": sid, "clip_id": clip.id, "job_id": job_id, "wallpaper_id": wp_id})

    return {
        "created": created,
        "skipped": skipped,
        "job_ids": job_ids,
        "total": len(created),
        "ok": True,
    }


@router.delete("/{clip_id}", response_model=Ok)
async def delete_clip(clip_id: str, session: AsyncSession = Depends(DbSession)) -> Ok:
    c = await session.get(Clip, clip_id)
    if not c:
        raise HTTPException(404, "片段不存在")
    delete_clip_files(c)  # 同步删除视频 + 缩略图物理文件
    await session.delete(c)
    await session.commit()
    return Ok(message="已删除")


@router.post("/batch-delete", response_model=Ok)
async def batch_delete_clips(body: dict, session: AsyncSession = Depends(DbSession)) -> Ok:
    """批量删除片段（含物理文件）。"""
    ids: list[str] = body.get("ids", [])
    if not ids:
        raise HTTPException(400, "请提供要删除的片段 ID 列表")
    # 先取出记录以便清理物理文件
    rows = (await session.execute(
        select(Clip).where(Clip.id.in_(ids))
    )).scalars().all()
    for c in rows:
        delete_clip_files(c)
    result = await session.execute(sa.delete(Clip).where(Clip.id.in_(ids)))
    await session.commit()
    count = result.rowcount
    return Ok(message=f"已删除 {count} 个片段")
