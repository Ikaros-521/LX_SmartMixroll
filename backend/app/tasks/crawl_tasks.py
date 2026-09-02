"""爬取任务处理函数。"""
from __future__ import annotations

import json
from typing import Any

import sqlalchemy as sa

from app.core.logging import get_logger
from app.db.session import db_session
from app.models import Song, Wallpaper
from app.tasks.task_manager import TaskManager, task_manager

logger = get_logger(__name__)


async def crawl_songs(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """批量爬取歌曲：搜索 + 下载（音频+歌词）。

    payload:
      - keyword: 搜索关键词
      - source: 音乐源（netease）
      - limit: 数量
      - download: 是否同时下载（默认 True）
    """
    keyword = payload.get("keyword", "")
    source = payload.get("source", "netease")
    limit = payload.get("limit", 20)
    download = payload.get("download", True)

    from app.core.config import media_subdir
    from app.services.providers import get_provider

    provider = get_provider(source)
    if provider is None:
        return {
            "keyword": keyword, "source": source,
            "found": 0, "downloaded": 0,
            "error": f"未知音乐源: {source}",
        }

    # 1. 搜索
    await task_manager.update_progress(job_id, 0.05, f"搜索 '{keyword}'")
    try:
        metas = await provider.search(keyword, limit=limit)
    except Exception as e:
        logger.exception("搜索失败")
        return {"keyword": keyword, "source": source, "found": 0, "downloaded": 0,
                "error": f"搜索失败: {e}"}

    if not metas:
        return {"keyword": keyword, "source": source, "found": 0, "downloaded": 0,
                "error": "未搜索到结果"}

    await task_manager.update_progress(job_id, 0.1, f"搜索到 {len(metas)} 首，开始入库")

    # 2. 入库（去重：同 source+source_id 不重复）
    audio_dir = media_subdir("audio")
    downloaded = 0
    skipped = 0
    failed = 0
    new_song_ids: list[str] = []

    for i, meta in enumerate(metas):
        pct = 0.1 + (i / max(1, len(metas))) * 0.85

        async with db_session() as s:
            # 查重
            existing = await s.execute(
                sa.select(Song).where(
                    Song.source == meta.source, Song.source_id == meta.source_id
                ).limit(1)
            )
            existing_song = existing.scalar_one_or_none()

            if existing_song:
                # 已存在，若已 ready 则跳过下载
                if existing_song.status == "ready" and existing_song.audio_path:
                    skipped += 1
                    await task_manager.update_progress(
                        job_id, pct, f"跳过已存在: {meta.title}"
                    )
                    continue
                # 否则复用记录
                song = existing_song
            else:
                song = Song(
                    source=meta.source,
                    source_id=meta.source_id,
                    title=meta.title,
                    artist=meta.artist,
                    album=meta.album,
                    duration=meta.duration,
                    cover_url=meta.cover_url,
                    heat=meta.heat,
                    tags=json.dumps(meta.tags, ensure_ascii=False) if meta.tags else None,
                    status="pending",
                )
                s.add(song)
                await s.commit()
                await s.refresh(song)

            new_song_ids.append(song.id)

            # 3. 下载
            if download:
                await task_manager.update_progress(
                    job_id, pct, f"下载 [{i+1}/{len(metas)}] {meta.title}"
                )
                try:
                    result = await provider.download(meta, str(audio_dir))
                    if result.success and result.audio_path:
                        song.audio_path = result.audio_path
                        song.lrc_path = result.lrc_path
                        song.lrc_format = result.lrc_format
                        song.duration = result.actual_duration or result.meta.duration or song.duration
                        song.album = result.meta.album or song.album
                        song.cover_url = result.meta.cover_url or song.cover_url
                        song.status = "ready"
                        song.error = None
                        downloaded += 1
                        logger.info("[crawl] ✓ %s - %s", meta.title, meta.artist)
                    else:
                        song.status = "error"
                        song.error = (result.error or "下载失败")[:500]
                        failed += 1
                        logger.warning("[crawl] ✗ %s: %s", meta.title, result.error)
                except Exception as e:
                    song.status = "error"
                    song.error = f"{type(e).__name__}: {e}"[:500]
                    failed += 1
                    logger.exception("[crawl] 下载异常: %s", meta.title)

                await s.commit()

    await task_manager.update_progress(job_id, 1.0, "完成")

    logger.info("[crawl_songs %s] 搜索=%d 下载=%d 跳过=%d 失败=%d",
                job_id, len(metas), downloaded, skipped, failed)

    return {
        "keyword": keyword,
        "source": source,
        "found": len(metas),
        "downloaded": downloaded,
        "skipped": skipped,
        "failed": failed,
        "song_ids": new_song_ids,
    }


async def download_songs(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """批量下载用户勾选的歌曲（搜索已在预览阶段完成）。

    payload:
      - songs: list[dict] — SongMeta 序列化列表
    """
    songs_data: list[dict] = payload.get("songs", [])
    if not songs_data:
        return {"downloaded": 0, "skipped": 0, "failed": 0, "error": "未提供歌曲列表"}

    from app.core.config import media_subdir
    from app.services.providers import get_provider

    audio_dir = media_subdir("audio")
    downloaded = 0
    skipped = 0
    failed = 0
    new_song_ids: list[str] = []

    # 按 source 分组获取 provider（支持多源混合下载）
    providers: dict[str, Any] = {}

    for i, meta_dict in enumerate(songs_data):
        pct = (i / max(1, len(songs_data))) * 0.9
        source = meta_dict.get("source", "netease")
        source_id = meta_dict.get("source_id", "")
        title = meta_dict.get("title", "未知")

        # 获取或缓存 provider
        if source not in providers:
            providers[source] = get_provider(source)
        provider = providers[source]
        if provider is None:
            failed += 1
            logger.warning("[download_songs] 未知音乐源: %s", source)
            continue

        await task_manager.update_progress(
            job_id, pct, f"下载 [{i+1}/{len(songs_data)}] {title}"
        )

        async with db_session() as s:
            # 去重：同 source+source_id 不重复
            existing = await s.execute(
                sa.select(Song).where(
                    Song.source == source, Song.source_id == source_id
                ).limit(1)
            )
            existing_song = existing.scalar_one_or_none()

            if existing_song:
                if existing_song.status == "ready" and existing_song.audio_path:
                    skipped += 1
                    await task_manager.update_progress(
                        job_id, pct, f"跳过已存在: {title}"
                    )
                    continue
                song = existing_song
            else:
                song = Song(
                    source=source,
                    source_id=source_id,
                    title=title,
                    artist=meta_dict.get("artist"),
                    album=meta_dict.get("album"),
                    duration=meta_dict.get("duration"),
                    cover_url=meta_dict.get("cover_url"),
                    heat=meta_dict.get("heat", 0),
                    tags=json.dumps(meta_dict.get("tags", []), ensure_ascii=False)
                    if meta_dict.get("tags") else None,
                    status="pending",
                )
                s.add(song)
                await s.commit()
                await s.refresh(song)

            new_song_ids.append(song.id)

            # 构建 SongMeta 对象用于下载
            from app.services.providers.base import SongMeta
            meta = SongMeta(
                source=source,
                source_id=source_id,
                title=title,
                artist=meta_dict.get("artist"),
                album=meta_dict.get("album"),
                duration=meta_dict.get("duration"),
                cover_url=meta_dict.get("cover_url"),
                heat=meta_dict.get("heat", 0),
                tags=meta_dict.get("tags", []),
            )

            # 下载
            try:
                result = await provider.download(meta, str(audio_dir))
                if result.success and result.audio_path:
                    song.audio_path = result.audio_path
                    song.lrc_path = result.lrc_path
                    song.lrc_format = result.lrc_format
                    song.duration = result.actual_duration or result.meta.duration or song.duration
                    song.album = result.meta.album or song.album
                    song.cover_url = result.meta.cover_url or song.cover_url
                    song.status = "ready"
                    song.error = None
                    downloaded += 1
                    logger.info("[download_songs] ✓ %s - %s", title, meta_dict.get("artist"))
                else:
                    song.status = "error"
                    song.error = (result.error or "下载失败")[:500]
                    failed += 1
                    logger.warning("[download_songs] ✗ %s: %s", title, result.error)
            except Exception as e:
                song.status = "error"
                song.error = f"{type(e).__name__}: {e}"[:500]
                failed += 1
                logger.exception("[download_songs] 下载异常: %s", title)

            await s.commit()

    await task_manager.update_progress(job_id, 1.0, "完成")

    logger.info("[download_songs %s] 下载=%d 跳过=%d 失败=%d",
                job_id, downloaded, skipped, failed)

    return {
        "downloaded": downloaded,
        "skipped": skipped,
        "failed": failed,
        "song_ids": new_song_ids,
    }


async def crawl_wallpapers(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """批量爬取素材（旧式关键词批量，兼容保留）。"""
    keyword = payload.get("keyword", "")
    source = payload.get("source", "pexels")
    limit = payload.get("limit", 20)

    logger.info(
        "[crawl_wallpapers %s] keyword=%s source=%s limit=%s", job_id, keyword, source, limit
    )
    await task_manager.update_progress(job_id, 0.5, "素材源需配置 API Key")
    return {
        "keyword": keyword,
        "source": source,
        "found": 0,
        "note": "阶段 4：需配置 PEXELS_API_KEY / PIXABAY_API_KEY",
    }


async def download_wallpapers(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """批量下载用户勾选的素材（搜索预览阶段已完成）。

    payload:
      - materials: list[dict] — MaterialMeta 序列化列表（含 source/source_id/media_type/url 等）
    """
    materials: list[dict] = payload.get("materials", [])
    if not materials:
        return {"downloaded": 0, "skipped": 0, "failed": 0, "error": "未提供素材列表"}

    from app.core.config import media_subdir
    from app.services.wallpaper import download_file, guess_ext

    wp_dir = media_subdir("wallpapers")
    downloaded = 0
    skipped = 0
    failed = 0
    new_wp_ids: list[str] = []

    for i, meta_dict in enumerate(materials):
        pct = (i / max(1, len(materials))) * 0.9
        source = meta_dict.get("source", "pixabay")
        source_id = meta_dict.get("source_id", "")
        media_type = meta_dict.get("media_type", "image")
        url = meta_dict.get("url", "")
        tag = meta_dict.get("tags", [])[0] if meta_dict.get("tags") else None
        theme = meta_dict.get("theme") or tag
        title = f"{source_id or media_type}"

        if not url:
            failed += 1
            logger.warning("[download_wallpapers] 素材缺少下载 URL: %s", source_id)
            continue

        await task_manager.update_progress(
            job_id, pct, f"下载 [{i+1}/{len(materials)}] {media_type} {source_id}"
        )

        async with db_session() as s:
            # 去重：同 source+source_id 且已 ready 则跳过
            existing = await s.execute(
                sa.select(Wallpaper).where(
                    Wallpaper.source == source, Wallpaper.source_id == source_id
                ).limit(1)
            )
            existing_wp = existing.scalar_one_or_none()
            if existing_wp and existing_wp.status == "ready" and existing_wp.local_path:
                skipped += 1
                await task_manager.update_progress(
                    job_id, pct, f"跳过已存在: {source_id}"
                )
                continue

            # 流式下载到 data/wallpapers
            ext = guess_ext(url, media_type)
            # 避免 id 中的 ":" 进入文件名
            safe_id = source_id.replace(":", "_")
            filename = f"{source}_{safe_id}.{ext}"
            dst = wp_dir / filename
            n = 1
            while dst.exists():
                dst = wp_dir / f"{source}_{safe_id}_{n}.{ext}"
                n += 1
            local_path = str(dst)

            ok = await download_file(url, local_path)
            if not ok:
                if existing_wp:
                    existing_wp.status = "error"
                    existing_wp.error = "下载失败"
                else:
                    s.add(Wallpaper(
                        source=source, source_id=source_id, url=url,
                        status="error", error="下载失败",
                    ))
                await s.commit()
                failed += 1
                logger.warning("[download_wallpapers] ✗ %s: 下载失败", source_id)
                continue

            # 视频探测时长 / 图片不探测
            duration = meta_dict.get("duration")
            width = meta_dict.get("width") or None
            height = meta_dict.get("height") or None
            # 元数据缺时长或分辨率时，从本地文件补全（图片源常不带分辨率）
            if (media_type == "video" and duration is None) or width is None or height is None:
                from app.tasks.ffmpeg import probe_media_info
                info = await probe_media_info(local_path)
                if duration is None:
                    duration = info.duration
                if width is None:
                    width = info.width
                if height is None:
                    height = info.height

            tags_json = json.dumps(meta_dict.get("tags", []), ensure_ascii=False)

            if existing_wp:
                wp = existing_wp
                wp.url = url
                wp.local_path = local_path
                wp.cover_url = meta_dict.get("cover_url")
                wp.width = width
                wp.height = height
                wp.duration = duration
                wp.theme = theme
                wp.tags = tags_json
                wp.status = "ready"
                wp.error = None
            else:
                wp = Wallpaper(
                    source=source,
                    source_id=source_id,
                    url=url,
                    cover_url=meta_dict.get("cover_url"),
                    local_path=local_path,
                    width=width,
                    height=height,
                    duration=duration,
                    theme=theme,
                    tags=tags_json,
                    status="ready",
                )
                s.add(wp)

            await s.commit()
            await s.refresh(wp)
            new_wp_ids.append(wp.id)
            downloaded += 1
            logger.info("[download_wallpapers] ✓ %s %s", media_type, source_id)

    await task_manager.update_progress(job_id, 1.0, "完成")

    logger.info("[download_wallpapers %s] 下载=%d 跳过=%d 失败=%d",
                job_id, downloaded, skipped, failed)

    return {
        "downloaded": downloaded,
        "skipped": skipped,
        "failed": failed,
        "wallpaper_ids": new_wp_ids,
    }


def register() -> None:
    """注册到 TaskManager。"""
    from app.models.job import (
        JOB_CRAWL_SONG,
        JOB_CRAWL_WALLPAPER,
        JOB_DOWNLOAD_SONGS,
        JOB_DOWNLOAD_WALLPAPERS,
    )
    task_manager.register(JOB_CRAWL_SONG, crawl_songs)
    task_manager.register(JOB_DOWNLOAD_SONGS, download_songs)
    task_manager.register(JOB_CRAWL_WALLPAPER, crawl_wallpapers)
    task_manager.register(JOB_DOWNLOAD_WALLPAPERS, download_wallpapers)

