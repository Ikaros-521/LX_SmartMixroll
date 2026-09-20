"""歌曲路由：列表/详情/编辑/搜索触发/本地导入/删除/试听。"""
from __future__ import annotations

import json
import mimetypes
import os
import re
from pathlib import Path
from typing import Any, Optional

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.models import Job, Song, STATUS_PENDING
from app.models.job import JOB_CRAWL_SONG, JOB_DOWNLOAD_SONGS
from app.schemas import NeteaseLoginRequest, Ok, SongDownloadBatchRequest, SongFilter, SongImportLocalRequest, SongSearchPreviewRequest, SongSearchRequest, SongUpdate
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


@router.post("/batch-delete", response_model=Ok)
async def batch_delete_songs(body: dict, session: AsyncSession = Depends(DbSession)) -> Ok:
    """批量删除歌曲。"""
    ids: list[str] = body.get("ids", [])
    if not ids:
        raise HTTPException(400, "请提供要删除的歌曲 ID 列表")
    result = await session.execute(sa.delete(Song).where(Song.id.in_(ids)))
    await session.commit()
    count = result.rowcount
    return Ok(message=f"已删除 {count} 首歌曲")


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


@router.get("/preview-url")
async def get_preview_url(source: str, source_id: str) -> dict:
    """获取歌曲试听 URL（用于搜索结果中直接试听，无需先下载）。"""
    from app.services.providers import get_provider

    provider = get_provider(source)
    if provider is None:
        raise HTTPException(400, f"未知音乐源: {source}")

    if not hasattr(provider, "get_audio_url"):
        raise HTTPException(400, f"该音乐源不支持试听: {source}")

    try:
        url = await provider.get_audio_url(source_id)
    except Exception as e:
        raise HTTPException(500, f"获取试听URL失败: {e}")

    if not url:
        raise HTTPException(404, "无法获取试听URL（该歌曲可能需要VIP或暂无资源）")

    return {"url": url}


def _norm_title(t: str | None) -> str:
    """标题规范化：去空白+小写，用于本地同名/互含匹配。"""
    if not t:
        return ""
    return re.sub(r"\s+", "", t.strip().lower())


def _local_match_rank(m_source: str, m_source_id: str, m_title: str, row) -> Optional[tuple[str, int]]:
    """计算搜索结果与本地歌曲的匹配等级：exact(3) > 同名(2) > 标题互含(1)。"""
    if m_source == row.source and m_source_id == row.source_id:
        return ("exact", 3)
    nt_m, nt_l = _norm_title(m_title), _norm_title(row.title)
    if not nt_m or not nt_l:
        return None
    if nt_m == nt_l:
        return ("title", 2)
    # 较短一方至少 2 字符才做互含，避免单字误报
    if len(nt_m) >= 2 and len(nt_l) >= 2 and (nt_m in nt_l or nt_l in nt_m):
        return ("fuzzy", 1)
    return None


@router.post("/search-preview")
async def search_preview(
    body: SongSearchPreviewRequest, session: AsyncSession = Depends(DbSession)
) -> dict:
    """纯搜索预览：调用音乐源搜索，直接返回结果列表（不写库、不创建任务）。

    同时与本地曲库匹配（source+source_id 精确 / 标题同名或互含），
    每条结果附带 local_match，前端据此标记"已入库"并直接试听本地音频，避免重复下载。
    """
    from app.services.providers import get_provider

    provider = get_provider(body.source)
    if provider is None:
        raise HTTPException(400, f"未知音乐源: {body.source}")

    try:
        metas = await provider.search(body.keyword, limit=body.limit)
    except Exception as e:
        raise HTTPException(500, f"搜索失败: {e}")

    # 个人曲库量级小，取必要列全量内存匹配
    # （排除 source=import 的伴生记录：它们不是可下载的音乐条目）
    rows = (
        await session.execute(
            select(
                Song.id,
                Song.source,
                Song.source_id,
                Song.title,
                Song.artist,
                Song.status,
                Song.audio_path,
            ).where(Song.status != "imported")
        )
    ).all()

    # 先为每条结果计算本地匹配，并收集未入库（无本地音频）的 id 供可播放性预检
    bests: list[Optional[tuple[bool, int, str, Any]]] = []
    need_check_ids: list[str] = []
    for m in metas:
        best: Optional[tuple[bool, int, str, Any]] = None
        for row in rows:
            matched = _local_match_rank(m.source, m.source_id, m.title, row)
            if matched is None:
                continue
            _, rank = matched
            has_audio = row.status == "ready" and bool(row.audio_path)
            if best is None or (has_audio, rank) > (best[0], best[1]):
                best = (has_audio, rank, matched[0], row)
        bests.append(best)
        if not (best and best[0]):
            need_check_ids.append(m.source_id)

    # 可播放性预检（网易云）：搜索阶段标出 VIP/仅试听/无版权，
    # 用户即可避开注定失败的歌曲；接口异常时静默无标记，下载侧仍有校验兜底
    playability: dict[str, dict] = {}
    if need_check_ids and hasattr(provider, "check_playability"):
        playability = await provider.check_playability(need_check_ids)

    songs = []
    for m, best in zip(metas, bests):
        entry = {
            "source": m.source,
            "source_id": m.source_id,
            "title": m.title,
            "artist": m.artist,
            "album": m.album,
            "duration": m.duration,
            "cover_url": m.cover_url,
            "heat": m.heat,
            "tags": m.tags,
        }
        p = playability.get(m.source_id)
        if p:
            entry["playability"] = p
        if best is not None:
            _, _, match_type, row = best
            entry["local_match"] = {
                "id": row.id,
                "title": row.title,
                "artist": row.artist,
                "source": row.source,
                "status": row.status,
                "has_audio": row.status == "ready" and bool(row.audio_path),
                "match": match_type,
            }
        songs.append(entry)
    return {"songs": songs, "total": len(songs)}


@router.post("/download-batch")
async def download_batch(body: SongDownloadBatchRequest) -> dict:
    """批量下载勾选的歌曲（创建异步任务）。返回 job_id。"""
    if not body.songs:
        raise HTTPException(400, "请至少选择一首歌曲")

    job_id = await task_manager.submit(
        JOB_DOWNLOAD_SONGS,
        {"songs": body.songs},
    )
    return {"job_id": job_id, "ok": True}


# ---------- 网易云账号登录 ----------

@router.post("/netease/login")
async def netease_login(body: NeteaseLoginRequest) -> dict:
    """网易云账号登录（手机+密码 或 直接粘贴 Cookie）。

    登录成功后 Cookie 持久化到文件，重启后自动加载。
    """
    from app.services.providers import get_provider

    provider = get_provider("netease")
    if not provider:
        raise HTTPException(500, "网易云 Provider 不可用")

    # 方式1：直接使用 Cookie
    if body.cookie and body.cookie.strip():
        return await provider.login_with_cookie(body.cookie.strip())

    # 方式2：手机号 + 密码
    if body.phone and body.password:
        return await provider.login(body.phone, body.password)

    raise HTTPException(400, "请提供手机号+密码，或直接粘贴 Cookie 字符串")


@router.get("/netease/status")
async def netease_status() -> dict:
    """查询网易云登录状态。"""
    from app.services.providers import get_provider

    provider = get_provider("netease")
    if not provider:
        return {"logged_in": False, "info": None}

    return {
        "logged_in": provider.is_logged_in,
        "info": provider.login_info,
    }


@router.post("/netease/logout")
async def netease_logout() -> dict:
    """登出网易云账号，清除 Cookie。"""
    from app.services.providers import get_provider

    provider = get_provider("netease")
    if provider:
        await provider.logout()
    return {"ok": True}


@router.post("/import-local")
async def import_local_song(
    body: SongImportLocalRequest, session: AsyncSession = Depends(DbSession)
) -> dict:
    """本地文件导入：建元数据 + 自动关联歌词 + 探测时长。

    - 自动探测同名 .lrc（如 song.mp3 → song.lrc）
    - 可选把文件复制到 data/audio 统一管理
    """
    import asyncio
    import os
    import os.path as op
    import shutil

    from app.core.config import media_subdir
    from app.tasks.ffmpeg import probe_duration

    if not os.path.exists(body.file_path):
        raise HTTPException(400, f"文件不存在: {body.file_path}")

    src = Path(body.file_path) if False else None  # 占位避免误用
    from pathlib import Path as _P
    src = _P(body.file_path)
    title = body.title or op.splitext(op.basename(body.file_path))[0]

    # 决定音频最终路径
    audio_dir = media_subdir("audio")
    if body.copy_file:
        dst_audio = audio_dir / f"{title}{src.suffix}".replace(":", "_")
        # 避免重名
        i = 1
        while dst_audio.exists():
            dst_audio = audio_dir / f"{title}_{i}{src.suffix}"
            i += 1
        shutil.copy2(body.file_path, dst_audio)
        audio_path = str(dst_audio)
    else:
        audio_path = body.file_path

    # 歌词：优先用户指定，否则探测同名 .lrc
    lrc_path = body.lrc_path
    if not lrc_path:
        candidate = src.with_suffix(".lrc")
        if candidate.exists():
            lrc_path = str(candidate)
    lrc_final_path = None
    if lrc_path and os.path.exists(lrc_path):
        if body.copy_file:
            lrc_dir = media_subdir("lrc")
            dst_lrc = lrc_dir / f"{title}.lrc"
            shutil.copy2(lrc_path, dst_lrc)
            lrc_final_path = str(dst_lrc)
        else:
            lrc_final_path = lrc_path

    # 探测音频时长
    duration = await probe_duration(audio_path)

    song = Song(
        source="local",
        title=title,
        artist=body.artist,
        album=body.album,
        style=body.style,
        theme=body.theme,
        duration=duration,
        audio_path=audio_path,
        lrc_path=lrc_final_path,
        lrc_format="lrc" if lrc_final_path else None,
        status="ready",
    )
    session.add(song)
    await session.commit()
    return _serialize(song)


@router.get("/{song_id}/audio")
async def stream_song_audio(
    song_id: str,
    session: AsyncSession = Depends(DbSession),
):
    """流式播放歌曲音频（支持 Range，可拖动进度条）。

    安全策略：
    - 仅通过 song_id 访问，不接受原始 path 参数
    - 路径必须存在且是歌曲关联的 audio_path
    - 仅当歌曲状态为 ready 时允许试听
    """
    song = await session.get(Song, song_id)
    if not song:
        raise HTTPException(404, "歌曲不存在")
    if song.status != "ready":
        raise HTTPException(400, f"歌曲未就绪，状态: {song.status}")
    if not song.audio_path or not os.path.exists(song.audio_path):
        raise HTTPException(404, "音频文件不存在")

    path = song.audio_path
    mime, _ = mimetypes.guess_type(path)
    if mime is None:
        mime = "audio/mpeg"

    filename = Path(path).name
    return FileResponse(
        path,
        media_type=mime,
        filename=filename,
        content_disposition_type="inline",
    )
