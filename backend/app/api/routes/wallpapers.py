"""壁纸路由。"""
from __future__ import annotations

import json
from typing import Any, Optional

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.models import Wallpaper
from app.models.job import JOB_CRAWL_WALLPAPER
from app.schemas import Ok, WallpaperSearchRequest
from app.tasks import task_manager

router = APIRouter(prefix="/wallpapers", tags=["wallpapers"])


def _serialize(w: Wallpaper) -> dict[str, Any]:
    return {
        "id": w.id,
        "source": w.source,
        "source_id": w.source_id,
        "url": w.url,
        "cover_url": w.cover_url,
        "local_path": w.local_path,
        "duration": w.duration,
        "width": w.width,
        "height": w.height,
        "theme": w.theme,
        "tags": json.loads(w.tags) if w.tags else [],
        "status": w.status,
        "error": w.error,
        "created_at": w.created_at.isoformat() if w.created_at else None,
    }


@router.get("")
async def list_wallpapers(
    keyword: Optional[str] = None,
    source: Optional[str] = None,
    theme: Optional[str] = None,
    status: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(DbSession),
):
    q = select(Wallpaper)
    cq = select(sa.func.count(Wallpaper.id))
    if source:
        q, cq = q.where(Wallpaper.source == source), cq.where(Wallpaper.source == source)
    if theme:
        q, cq = q.where(Wallpaper.theme == theme), cq.where(Wallpaper.theme == theme)
    if status:
        q, cq = q.where(Wallpaper.status == status), cq.where(Wallpaper.status == status)
    if keyword:
        like = f"%{keyword}%"
        cond = Wallpaper.theme.like(like)
        q, cq = q.where(cond), cq.where(cond)

    total = (await session.execute(cq)).scalar() or 0
    q = q.order_by(Wallpaper.created_at.desc()).limit(page_size).offset((page - 1) * page_size)
    items = (await session.execute(q)).scalars().all()
    return {
        "items": [_serialize(w) for w in items],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/{wid}")
async def get_wallpaper(wid: str, session: AsyncSession = Depends(DbSession)) -> dict:
    w = await session.get(Wallpaper, wid)
    if not w:
        raise HTTPException(404, "壁纸不存在")
    return _serialize(w)


@router.delete("/{wid}", response_model=Ok)
async def delete_wallpaper(wid: str, session: AsyncSession = Depends(DbSession)) -> Ok:
    w = await session.get(Wallpaper, wid)
    if not w:
        raise HTTPException(404, "壁纸不存在")
    await session.delete(w)
    await session.commit()
    return Ok(message="已删除")


@router.post("/batch-delete", response_model=Ok)
async def batch_delete_wallpapers(body: dict, session: AsyncSession = Depends(DbSession)) -> Ok:
    """批量删除壁纸。"""
    ids: list[str] = body.get("ids", [])
    if not ids:
        raise HTTPException(400, "请提供要删除的壁纸 ID 列表")
    result = await session.execute(sa.delete(Wallpaper).where(Wallpaper.id.in_(ids)))
    await session.commit()
    count = result.rowcount
    return Ok(message=f"已删除 {count} 张壁纸")


@router.post("/search")
async def search_wallpapers(body: WallpaperSearchRequest) -> dict:
    """触发壁纸爬取任务。"""
    job_id = await task_manager.submit(
        JOB_CRAWL_WALLPAPER,
        {
            "keyword": body.keyword,
            "source": body.source,
            "limit": body.limit,
            "theme": body.theme,
        },
    )
    return {"job_id": job_id, "ok": True}


@router.post("/import-local")
async def import_local_wallpaper(
    body: dict, session: AsyncSession = Depends(DbSession)
) -> dict:
    """本地壁纸导入（视频或图片）。

    body:
      - file_path: 本地文件路径
      - theme: 主题（可选）
      - copy: 是否复制到 data/wallpapers（默认 True）
    """
    import os
    import os.path as op
    import shutil
    from pathlib import Path

    from app.core.config import media_subdir
    from app.tasks.ffmpeg import probe_duration

    file_path = body.get("file_path")
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(400, f"文件不存在: {file_path}")

    src = Path(file_path)
    do_copy = body.get("copy", True)
    wp_dir = media_subdir("wallpapers")
    if do_copy:
        dst = wp_dir / src.name
        i = 1
        while dst.exists():
            dst = wp_dir / f"{src.stem}_{i}{src.suffix}"
            i += 1
        shutil.copy2(file_path, dst)
        local_path = str(dst)
    else:
        local_path = file_path

    duration = await probe_duration(local_path)
    wp = Wallpaper(
        source="local",
        url=None,
        local_path=local_path,
        duration=duration,
        theme=body.get("theme"),
        status="ready",
    )
    session.add(wp)
    await session.commit()
    return _serialize(wp)
