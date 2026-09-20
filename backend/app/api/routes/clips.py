"""Clip 路由：单首成品列表/详情/触发合成/导入本地视频/删除。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import sqlalchemy as sa
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.api.deps import get_default_template
from app.core.logging import get_logger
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

logger = get_logger(__name__)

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


# ──────────────────────────────────────────────
# 本地视频导入
# ──────────────────────────────────────────────

_ALLOWED_IMPORT_EXT = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v", ".flv"}


def _detect_ratio(width: Optional[int], height: Optional[int]) -> str:
    """按宽高归类到系统支持的两种规格（横屏 16:9 / 竖屏 9:16）。"""
    if width and height and height > width:
        return "9:16"
    return "16:9"


def _sanitize_stem(name: str) -> str:
    """清理文件名中的非法/干扰字符（与合成输出命名规则一致）。"""
    for ch in '<>:"/\\|?*\'':
        name = name.replace(ch, "_")
    return name


def _unique_dst(directory: Path, original: str) -> Path:
    """在同目录下生成不重名的目标路径（重名追加 _1/_2…）。"""
    dst = directory / original
    i = 1
    while dst.exists():
        dst = directory / f"{Path(original).stem}_{i}{Path(original).suffix}"
        i += 1
    return dst


async def _register_imported_video(
    session: AsyncSession, *, dst: Path, title: str, artist: Optional[str]
) -> Clip:
    """把已落盘的视频文件登记为 Song(source=import) + Clip(ready)。

    复用现有结构：列表展示/搜索走 Song join，混排（自定义与规则）都
    基于 Clip join Song，导入片段无需任何特殊处理即可参与。
    调用方负责 commit。
    """
    from app.core.config import media_subdir
    from app.tasks.ffmpeg import probe_media_info

    # 探测分辨率/时长（失败不阻塞导入，字段留空）
    try:
        info = await probe_media_info(str(dst))
    except Exception:  # noqa: BLE001
        info = None
    duration = info.duration if info else None
    width = info.width if info else None
    height = info.height if info else None

    template = await get_default_template(session)
    if not template:
        raise HTTPException(400, "无默认模板，无法登记导入片段")

    song = Song(
        source="import",
        title=title,
        artist=artist or None,
        duration=duration,
        # 专用状态：不进入「已就绪歌曲」渲染流程（无音频文件），仅作片段的展示元数据
        status="imported",
    )
    session.add(song)
    await session.flush()

    clip = Clip(
        song_id=song.id,
        template_id=template.id,
        ratio=_detect_ratio(width, height),
        mode="full",
        path=str(dst),
        duration=duration,
        width=width,
        height=height,
        status="ready",
    )
    session.add(clip)
    await session.flush()
    return clip


async def _generate_clip_thumbnail(session: AsyncSession, clip: Clip) -> None:
    """为导入片段生成缩略图。失败仅告警，不影响导入。

    seek 目标取 min(2s, 时长一半)：导入的短视频（如 2 秒）若直接 -ss 2
    会落到视频结尾取不到帧。仍失败时退回第一帧兜底。
    """
    from app.core.config import media_subdir
    from app.tasks.ffmpeg import run_ffmpeg

    if not clip.path:
        return
    try:
        thumb_dir = media_subdir("thumbnails")
        thumb_path = thumb_dir / f"{Path(clip.path).stem}.jpg"
        seek = min(2.0, clip.duration / 2) if clip.duration and clip.duration > 0 else 2.0
        base_args = [
            "-i", str(clip.path), "-frames:v", "1",
            "-vf", "scale=480:-1", "-q:v", "3",
        ]
        await run_ffmpeg(
            ["-ss", f"{seek:.2f}", *base_args, str(thumb_path)],
            label="clip-import-thumbnail",
        )
        if not thumb_path.exists() and seek > 0:
            await run_ffmpeg([*base_args, str(thumb_path)], label="clip-import-thumb-fallback")
        if thumb_path.exists():
            await session.execute(
                sa.update(Clip).where(Clip.id == clip.id)
                .values(thumbnail_path=str(thumb_path))
            )
            await session.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning("导入片段缩略图生成失败 %s: %s", clip.path, e)


@router.post("/import-upload")
async def import_clips_upload(
    files: list[UploadFile] = File(...),
    artist: Optional[str] = Form(None),
    session: AsyncSession = Depends(DbSession),
) -> dict:
    """批量上传本地视频导入为片段。

    - 每个视频登记一条 source=import 的伴生歌曲（status=imported）+ 一条 ready 片段
    - 文件复制保存到 data/clips，删除片段时连同伴生歌曲与副本一并清理
    - 宽高比按分辨率自动归类 16:9 / 9:16
    """
    from app.core.config import media_subdir

    if not files:
        raise HTTPException(400, "未收到任何文件")

    clips_dir = media_subdir("clips")
    created: list[dict] = []
    skipped: list[dict] = []

    for f in files:
        original = f.filename or "unnamed"
        ext = Path(original).suffix.lower()
        if ext not in _ALLOWED_IMPORT_EXT:
            skipped.append({"filename": original, "reason": f"不支持的格式: {ext}"})
            continue

        dst = _unique_dst(clips_dir, f"{_sanitize_stem(Path(original).stem)}{ext}")

        # 流式写入磁盘
        try:
            with open(dst, "wb") as out:
                while True:
                    chunk = await f.read(1024 * 1024)  # 1MB
                    if not chunk:
                        break
                    out.write(chunk)
        except Exception as e:  # noqa: BLE001
            try:
                dst.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
            skipped.append({"filename": original, "reason": f"保存失败: {e}"})
            continue
        finally:
            await f.close()

        try:
            clip = await _register_imported_video(
                session, dst=dst, title=Path(original).stem, artist=artist,
            )
            await session.commit()
            await session.refresh(clip)
        except Exception as e:  # noqa: BLE001
            await session.rollback()
            # 登记失败则不留半成品文件
            try:
                dst.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
            skipped.append({"filename": original, "reason": f"登记失败: {e}"})
            continue

        await _generate_clip_thumbnail(session, clip)
        created.append(_serialize(clip))

    return {"created": created, "skipped": skipped, "total": len(created), "ok": True}


@router.post("/import-local")
async def import_clips_local(
    body: dict, session: AsyncSession = Depends(DbSession)
) -> dict:
    """从服务端可访问的本地路径导入视频（免上传大文件）。

    body:
      - file_paths: 视频绝对路径列表
      - artist: 可选，应用于本次导入的全部片段
    文件会复制到 data/clips；删除片段时删除副本、不动源文件。
    """
    import shutil

    from app.core.config import media_subdir

    file_paths: list[str] = body.get("file_paths") or []
    artist: Optional[str] = body.get("artist") or None
    if not file_paths:
        raise HTTPException(400, "file_paths 不能为空")

    clips_dir = media_subdir("clips")
    created: list[dict] = []
    skipped: list[dict] = []

    for raw in file_paths:
        src = Path(raw)
        name = src.name
        if not src.is_file():
            skipped.append({"filename": name, "reason": "文件不存在"})
            continue
        ext = src.suffix.lower()
        if ext not in _ALLOWED_IMPORT_EXT:
            skipped.append({"filename": name, "reason": f"不支持的格式: {ext}"})
            continue

        dst = _unique_dst(clips_dir, f"{_sanitize_stem(src.stem)}{ext}")
        try:
            shutil.copy2(src, dst)
        except Exception as e:  # noqa: BLE001
            skipped.append({"filename": name, "reason": f"复制失败: {e}"})
            continue

        try:
            clip = await _register_imported_video(
                session, dst=dst, title=src.stem, artist=artist,
            )
            await session.commit()
            await session.refresh(clip)
        except Exception as e:  # noqa: BLE001
            await session.rollback()
            try:
                dst.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
            skipped.append({"filename": name, "reason": f"登记失败: {e}"})
            continue

        await _generate_clip_thumbnail(session, clip)
        created.append(_serialize(clip))

    return {"created": created, "skipped": skipped, "total": len(created), "ok": True}


@router.delete("/{clip_id}", response_model=Ok)
async def delete_clip(clip_id: str, session: AsyncSession = Depends(DbSession)) -> Ok:
    c = await session.get(Clip, clip_id)
    if not c:
        raise HTTPException(404, "片段不存在")
    await _delete_clip_row(session, c)
    await session.commit()
    return Ok(message="已删除")


@router.post("/batch-delete", response_model=Ok)
async def batch_delete_clips(body: dict, session: AsyncSession = Depends(DbSession)) -> Ok:
    """批量删除片段（含物理文件）。"""
    ids: list[str] = body.get("ids", [])
    if not ids:
        raise HTTPException(400, "请提供要删除的片段 ID 列表")
    # 先取出记录以便清理物理文件与伴生导入歌曲
    rows = (await session.execute(
        select(Clip).where(Clip.id.in_(ids))
    )).scalars().all()
    for c in rows:
        await _delete_clip_row(session, c)
    await session.commit()
    return Ok(message=f"已删除 {len(rows)} 个片段")


async def _delete_clip_row(session: AsyncSession, clip: Clip) -> None:
    """删除片段：清理物理文件；伴生的导入歌曲（source=import）一并移除。"""
    delete_clip_files(clip)
    song = clip.song
    await session.delete(clip)
    if song is not None and song.source == "import":
        await session.delete(song)
