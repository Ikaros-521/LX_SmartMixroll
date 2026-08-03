"""歌曲路由：列表/详情/编辑/搜索触发/本地导入/删除。"""
from __future__ import annotations

import json
from typing import Any, Optional

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.models import Job, Song, STATUS_PENDING
from app.models.job import JOB_CRAWL_SONG
from app.schemas import Ok, SongFilter, SongImportLocalRequest, SongSearchRequest, SongUpdate
from app.tasks import task_manager

router = APIRouter(prefix="/songs", tags=["songs"])


def _serialize(song: Song) -> dict[str, Any]:
    return {
        "id": song.id,
        "source": song.source,
        "source_id": song.source_id,
        "title": song.title,
        "artist": song.artist,
        "album": song.album,
        "duration": song.duration,
        "cover_url": song.cover_url,
        "style": song.style,
        "theme": song.theme,
        "heat": song.heat,
        "tags": json.loads(song.tags) if song.tags else [],
        "audio_path": song.audio_path,
        "lrc_path": song.lrc_path,
        "lrc_format": song.lrc_format,
        "status": song.status,
        "error": song.error,
        "created_at": song.created_at.isoformat() if song.created_at else None,
    }


@router.get("")
async def list_songs(
    keyword: Optional[str] = None,
    source: Optional[str] = None,
    artist: Optional[str] = None,
    style: Optional[str] = None,
    theme: Optional[str] = None,
    status: Optional[str] = None,
    order_by: str = "created_at",
    desc: bool = True,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(DbSession),
):
    """曲库列表（带筛选/排序/分页）。"""
    q = select(Song)
    cq = select(sa.func.count(Song.id))

    if keyword:
        like = f"%{keyword}%"
        cond = sa.or_(Song.title.like(like), Song.artist.like(like))
        q, cq = q.where(cond), cq.where(cond)
    if source:
        q, cq = q.where(Song.source == source), cq.where(Song.source == source)
    if artist:
        q, cq = q.where(Song.artist == artist), cq.where(Song.artist == artist)
    if style:
        q, cq = q.where(Song.style == style), cq.where(Song.style == style)
    if theme:
        q, cq = q.where(Song.theme == theme), cq.where(Song.theme == theme)
    if status:
        q, cq = q.where(Song.status == status), cq.where(Song.status == status)

    # 排序
    col = getattr(Song, order_by, Song.created_at)
    q = q.order_by(col.desc() if desc else col.asc())

    total = (await session.execute(cq)).scalar() or 0
    q = q.limit(page_size).offset((page - 1) * page_size)
    songs = (await session.execute(q)).scalars().all()

    return {
        "items": [_serialize(s) for s in songs],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/{song_id}")
async def get_song(song_id: str, session: AsyncSession = Depends(DbSession)) -> dict:
    song = await session.get(Song, song_id)
    if not song:
        raise HTTPException(404, "歌曲不存在")
    return _serialize(song)


@router.patch("/{song_id}")
async def update_song(
    song_id: str, body: SongUpdate, session: AsyncSession = Depends(DbSession)
) -> dict:
    song = await session.get(Song, song_id)
    if not song:
        raise HTTPException(404, "歌曲不存在")
    data = body.model_dump(exclude_unset=True)
    if "tags" in data and data["tags"] is not None:
        data["tags"] = json.dumps(data["tags"], ensure_ascii=False)
    for k, v in data.items():
        setattr(song, k, v)
    await session.commit()
    return _serialize(song)


@router.delete("/{song_id}", response_model=Ok)
async def delete_song(song_id: str, session: AsyncSession = Depends(DbSession)) -> Ok:
    song = await session.get(Song, song_id)
    if not song:
        raise HTTPException(404, "歌曲不存在")
    await session.delete(song)
    await session.commit()
    return Ok(message="已删除")


@router.post("/search")
async def search_songs(body: SongSearchRequest) -> dict:
    """触发搜索+下载任务（异步）。返回 job_id。"""
    job_id = await task_manager.submit(
        JOB_CRAWL_SONG,
        {
            "keyword": body.keyword,
            "source": body.source,
            "limit": body.limit,
            "download": True,
        },
    )
    return {"job_id": job_id, "ok": True}


@router.post("/import-local")
async def import_local_song(
    body: SongImportLocalRequest, session: AsyncSession = Depends(DbSession)
) -> dict:
    """本地文件导入：只建元数据，标记 pending（歌词后续补）。"""
    import os

    if not os.path.exists(body.file_path):
        raise HTTPException(400, f"文件不存在: {body.file_path}")

    import os.path as op

    title = body.title or op.splitext(op.basename(body.file_path))[0]
    song = Song(
        source="local",
        title=title,
        artist=body.artist,
        style=body.style,
        theme=body.theme,
        audio_path=body.file_path,
        status="ready",
    )
    session.add(song)
    await session.commit()
    return _serialize(song)
