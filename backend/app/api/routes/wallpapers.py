"""壁纸/素材路由。"""
from __future__ import annotations

import json
from typing import Any, Optional

import sqlalchemy as sa
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.models import Wallpaper
from app.models.job import JOB_CRAWL_WALLPAPER, JOB_DOWNLOAD_WALLPAPERS
from app.schemas import (
    MaterialDownloadBatchRequest,
    MaterialSearchPreviewRequest,
    Ok,
    WallpaperSearchRequest,
    WallpaperUpdate,
)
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
        raise HTTPException(404, "素材不存在")
    return _serialize(w)


@router.patch("/{wid}")
async def update_wallpaper(
    wid: str, body: WallpaperUpdate, session: AsyncSession = Depends(DbSession)
) -> dict:
    """手动编辑素材元数据（标签/主题/分辨率/时长）。

    用于修正探测失败的分辨率、补充分类标签或调整主题，便于合成时按规格匹配素材。
    """
    w = await session.get(Wallpaper, wid)
    if not w:
        raise HTTPException(404, "素材不存在")
    data = body.model_dump(exclude_unset=True)
    if "tags" in data and data["tags"] is not None:
        data["tags"] = json.dumps(data["tags"], ensure_ascii=False)
    for k, v in data.items():
        setattr(w, k, v)
    await session.commit()
    return _serialize(w)


@router.delete("/{wid}", response_model=Ok)
async def delete_wallpaper(wid: str, session: AsyncSession = Depends(DbSession)) -> Ok:
    w = await session.get(Wallpaper, wid)
    if not w:
        raise HTTPException(404, "素材不存在")
    await session.delete(w)
    await session.commit()
    return Ok(message="已删除")


@router.post("/batch-delete", response_model=Ok)
async def batch_delete_wallpapers(body: dict, session: AsyncSession = Depends(DbSession)) -> Ok:
    """批量删除素材。"""
    ids: list[str] = body.get("ids", [])
    if not ids:
        raise HTTPException(400, "请提供要删除的素材 ID 列表")
    result = await session.execute(sa.delete(Wallpaper).where(Wallpaper.id.in_(ids)))
    await session.commit()
    count = result.rowcount
    return Ok(message=f"已删除 {count} 个素材")


@router.post("/search")
async def search_wallpapers(body: WallpaperSearchRequest) -> dict:
    """触发素材爬取任务（旧式关键词批量，兼容保留）。"""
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


@router.post("/search-preview")
async def search_preview_materials(body: MaterialSearchPreviewRequest) -> dict:
    """纯搜索预览：调对应素材源返回列表（不写库、不创建任务）。"""
    from app.services.wallpaper import ProviderNotConfigured, search

    if body.media_type not in ("image", "video"):
        raise HTTPException(400, "media_type 只能是 image 或 video")

    try:
        metas = await search(
            body.source,
            body.keyword,
            media_type=body.media_type,
            limit=body.limit,
            orientation=body.orientation,
        )
    except ProviderNotConfigured as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"搜索失败: {e}")

    return {"materials": [m.to_dict() for m in metas], "total": len(metas)}


@router.post("/download-batch")
async def download_batch_materials(body: MaterialDownloadBatchRequest) -> dict:
    """批量下载勾选的素材（创建异步任务）。返回 job_id。"""
    if not body.materials:
        raise HTTPException(400, "请至少选择一个素材")

    job_id = await task_manager.submit(
        JOB_DOWNLOAD_WALLPAPERS,
        {"materials": [m.model_dump() for m in body.materials]},
    )
    return {"job_id": job_id, "ok": True}



@router.post("/import-local")
async def import_local_wallpaper(
    body: dict, session: AsyncSession = Depends(DbSession)
) -> dict:
    """本地素材导入（视频或图片）。

    body:
      - file_path: 本地文件路径
      - theme: 主题（可选）
      - copy: 是否复制到 data/wallpapers（默认 True）
    """
    import os
    import shutil
    from pathlib import Path

    from app.core.config import media_subdir
    from app.tasks.ffmpeg import probe_media_info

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

    # 一次性探测分辨率 + 时长 + 类型（视频/图片）
    info = await probe_media_info(local_path)
    wp = Wallpaper(
        source="local",
        url=None,
        local_path=local_path,
        duration=info.duration,
        width=info.width,
        height=info.height,
        theme=body.get("theme"),
        status="ready",
    )
    session.add(wp)
    await session.commit()
    return _serialize(wp)


# 允许上传的扩展名（与导入/合成兼容的格式一致）
_ALLOWED_UPLOAD_EXT = {
    # 视频
    ".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v", ".flv",
    # 图片
    ".jpg", ".jpeg", ".png", ".webp", ".bmp",
}


@router.post("/upload")
async def upload_wallpapers(
    files: list[UploadFile] = File(...),
    theme: Optional[str] = Form(None),
    session: AsyncSession = Depends(DbSession),
) -> dict:
    """多文件拖拽上传导入。

    - 支持同时上传多个视频/图片文件
    - 自动按扩展名过滤非法文件
    - 保存到 data/wallpapers，探测分辨率/时长后入库
    """
    from pathlib import Path

    from app.core.config import media_subdir

    if not files:
        raise HTTPException(400, "未收到任何文件")

    wp_dir = media_subdir("wallpapers")
    created: list[dict] = []
    skipped: list[dict] = []

    for f in files:
        original = f.filename or "unnamed"
        ext = Path(original).suffix.lower()
        if ext not in _ALLOWED_UPLOAD_EXT:
            skipped.append({"filename": original, "reason": f"不支持的格式: {ext}"})
            continue

        # 避免重名
        dst = wp_dir / Path(original).name
        i = 1
        while dst.exists():
            dst = wp_dir / f"{Path(original).stem}_{i}{ext}"
            i += 1

        # 流式写入磁盘
        try:
            with open(dst, "wb") as out:
                while True:
                    chunk = await f.read(1024 * 1024)  # 1MB
                    if not chunk:
                        break
                    out.write(chunk)
        except Exception as e:  # noqa: BLE001
            # 写入失败则清理半成品文件
            try:
                dst.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
            skipped.append({"filename": original, "reason": f"保存失败: {e}"})
            continue
        finally:
            await f.close()

        local_path = str(dst)

        # 探测媒体信息（失败不阻塞导入）
        from app.tasks.ffmpeg import probe_media_info

        try:
            info = await probe_media_info(local_path)
        except Exception:  # noqa: BLE001
            info = None

        wp = Wallpaper(
            source="local",
            url=None,
            local_path=local_path,
            duration=info.duration if info else None,
            width=info.width if info else None,
            height=info.height if info else None,
            theme=theme,
            status="ready",
        )
        session.add(wp)
        await session.commit()
        await session.refresh(wp)
        created.append(_serialize(wp))

    return {
        "created": created,
        "skipped": skipped,
        "total": len(created),
        "ok": True,
    }


@router.post("/backfill-meta")
async def backfill_wallpaper_meta(
    body: dict | None = None, session: AsyncSession = Depends(DbSession)
) -> dict:
    """回填存量素材缺失的像素信息（width/height/duration）。

    扫描 status=ready 且 local_path 存在但 width/height 为空的素材，
    重新探测本地文件并写入。便于合成时按分辨率匹配素材。

    body 可选:
      - ids: 仅回填指定 id 列表（不传则扫描全部缺信息的）
      - limit: 最多处理多少条（默认 500）
    """
    import os

    from app.tasks.ffmpeg import probe_media_info

    body = body or {}
    ids = body.get("ids")
    limit = int(body.get("limit", 500))

    q = select(Wallpaper).where(
        Wallpaper.status == "ready",
        Wallpaper.local_path.isnot(None),
    ).where(
        (Wallpaper.width.is_(None)) | (Wallpaper.height.is_(None))
    )
    if ids:
        q = q.where(Wallpaper.id.in_(ids))
    q = q.limit(limit)

    rows = (await session.execute(q)).scalars().all()
    updated, missing, failed = [], [], []

    for w in rows:
        if not w.local_path or not os.path.exists(w.local_path):
            missing.append(w.id)
            continue
        try:
            info = await probe_media_info(w.local_path)
        except Exception:  # noqa: BLE001
            failed.append(w.id)
            continue
        if info.width is None and info.height is None:
            failed.append(w.id)
            continue
        w.width = info.width
        w.height = info.height
        if info.duration is not None:
            w.duration = info.duration
        updated.append({"id": w.id, "width": w.width, "height": w.height})

    if updated:
        await session.commit()

    return {
        "updated": updated,
        "missing": missing,   # 本地文件丢失
        "failed": failed,     # 探测失败
        "total": len(rows),
        "ok": True,
    }
