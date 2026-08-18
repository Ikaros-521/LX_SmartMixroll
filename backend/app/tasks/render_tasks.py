"""单首合成任务处理函数。"""
from __future__ import annotations

import datetime as dt
from typing import Any

import asyncio
import sqlalchemy as sa

from app.core.logging import get_logger
from app.db.session import db_session
from app.models import Clip, Song, Template, Wallpaper
from app.models.job import STATUS_FAILED
from app.services.render.compose import ComposeInput, compose_clip
from app.services.render.lyrics import parse_lrc_file
from app.tasks.task_manager import task_manager

logger = get_logger(__name__)


async def render_clip(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """合成单首音乐视频。

    payload:
      - song_id
      - wallpaper_id (可选)
      - template_id (可选)
      - clip_id (预创建的 Clip 记录 id)
      - ratio: "16:9" / "9:16"
      - mode: "full" / "high_chorus"
    """
    song_id = payload["song_id"]
    clip_id = payload.get("clip_id")
    wallpaper_id = payload.get("wallpaper_id")
    ratio = payload.get("ratio", "16:9")
    mode = payload.get("mode", "full")

    logger.info("[render_clip %s] song=%s ratio=%s mode=%s", job_id, song_id, ratio, mode)

    # 标记 Clip 进入 rendering
    if clip_id:
        async with db_session() as s:
            await s.execute(
                sa.update(Clip).where(Clip.id == clip_id).values(status="rendering")
            )
            await s.commit()

    try:
        result = await _do_render(job_id, payload, song_id, wallpaper_id, ratio, mode, clip_id)
    except Exception as e:
        import traceback
        err = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
        logger.exception("[render_clip %s] 失败", job_id)
        if clip_id:
            async with db_session() as s:
                await s.execute(
                    sa.update(Clip)
                    .where(Clip.id == clip_id)
                    .values(status="error", error=err[:1000])
                )
                await s.commit()
        raise

    # 落库 Clip
    if clip_id:
        async with db_session() as s:
            await s.execute(
                sa.update(Clip)
                .where(Clip.id == clip_id)
                .values(
                    status="ready",
                    path=result["path"],
                    duration=result["duration"],
                    width=result["width"],
                    height=result["height"],
                    error=None,
                )
            )
            await s.commit()

    return result


async def _pick_random_wallpaper(session, ratio: str | None = None) -> Wallpaper | None:
    """从素材库随机选一个可用的壁纸（status=ready 且有本地文件）。"""
    import random
    from sqlalchemy import select, func

    q = select(Wallpaper).where(
        Wallpaper.status == "ready",
        Wallpaper.local_path.isnot(None),
    )
    # 统计总数后随机偏移
    cq = select(func.count()).select_from(q.subquery())
    total = (await session.execute(cq)).scalar() or 0
    if total <= 0:
        return None
    offset = random.randint(0, total - 1)
    wp = (await session.execute(q.offset(offset).limit(1))).scalar_one_or_none()
    return wp


async def _do_render(
    job_id: str,
    payload: dict,
    song_id: str,
    wallpaper_id: str | None,
    ratio: str,
    mode: str,
    clip_id: str | None = None,
) -> dict[str, Any]:
    """实际合成。"""
    import uuid
    from pathlib import Path

    from app.core.config import media_subdir

    # 1. 读 Song
    async with db_session() as s:
        song = await s.get(Song, song_id)
        if not song:
            raise ValueError(f"歌曲不存在: {song_id}")
        audio_path = song.audio_path
        title = song.title
        artist = song.artist or ""
        lrc_path = song.lrc_path

        # 读 Wallpaper：手动指定优先；否则从素材库随机选一个
        bg_path = None
        chosen_wp_id = wallpaper_id
        if wallpaper_id:
            wp = await s.get(Wallpaper, wallpaper_id)
            if wp and wp.local_path:
                bg_path = wp.local_path
            else:
                logger.warning("[render_clip %s] 指定 wallpaper_id=%s 无效，尝试随机选择", job_id, wallpaper_id)
        if not bg_path:
            wp = await _pick_random_wallpaper(s, ratio)
            if wp:
                bg_path = wp.local_path
                chosen_wp_id = wp.id
                logger.info("[render_clip %s] 随机选中壁纸 id=%s path=%s", job_id, wp.id, Path(wp.local_path).name)
            else:
                logger.info("[render_clip %s] 素材库无可用壁纸，将使用渐变兜底背景", job_id)

        # 把最终用的 wallpaper_id 写回 Clip（便于前端展示）
        if clip_id and chosen_wp_id:
            await s.execute(
                sa.update(Clip).where(Clip.id == clip_id).values(wallpaper_id=chosen_wp_id)
            )
            await s.commit()

    if not audio_path:
        raise ValueError("歌曲缺少音频文件 (audio_path 为空)")

    await task_manager.update_progress(job_id, 0.05, "准备素材")

    # 2. 解析歌词
    lyrics = None
    if lrc_path:
        import os
        if os.path.exists(lrc_path):
            lyrics = parse_lrc_file(lrc_path)
            await task_manager.update_progress(
                job_id, 0.1, f"歌词就绪 ({len(lyrics.lines)} 行)"
            )

    # 3. 输出路径
    clips_dir = media_subdir("clips")
    out_name = f"{title[:30]}_{ratio.replace(':', 'x')}_{uuid.uuid4().hex[:6]}.mp4"
    # 清理文件名非法字符；撇号会导致 ffmpeg filtergraph 里单引号串提前结束，
    # 一并替换掉，避免后续字幕/缩略图滤镜解析错位。
    for ch in '<>:"/\\|?*\'':
        out_name = out_name.replace(ch, "_")
    out_path = clips_dir / out_name

    # 4. 进度回调（映射 0.1~0.95）
    last = [0.1]
    # 回调会在 ffmpeg 子线程里被调用，需要拿到当前事件循环把协程调度回来。
    # 在此处（仍在事件循环里）捕获 loop，避免子线程里拿不到 running loop。
    main_loop = asyncio.get_running_loop()

    def on_progress(p: float) -> None:
        mapped = 0.1 + p * 0.85
        if mapped - last[0] > 0.05:
            last[0] = mapped
            # on_progress 是同步回调（在 ffmpeg 子线程里跑），不能直接 await，
            # 也不能用 asyncio.create_task（子线程无 running loop，且会产生
            # 「coroutine was never awaited」的 RuntimeWarning）。改用
            # run_coroutine_threadsafe 把协程安全地调度回主事件循环。
            asyncio.run_coroutine_threadsafe(
                task_manager.update_progress(job_id, mapped, f"合成中 {int(p*100)}%"),
                main_loop,
            )

    # 5. 高潮检测（high_chorus 模式且未指定区间时）
    chorus_range = payload.get("chorus_range")
    if mode == "high_chorus" and not chorus_range:
        await task_manager.update_progress(job_id, 0.11, "检测高潮片段")
        try:
            from app.services.analyze import detect_chorus
            chorus_range = await detect_chorus(
                audio_path,
                title=title,
                artist=artist,
                lrc_path=lrc_path,
            )
            logger.info("[render_clip %s] 检测到高潮区间: [%.1f, %.1f] (mode=%s)",
                        job_id, chorus_range[0], chorus_range[1],
                        __import__("app.core.config", fromlist=["settings"]).CHORUS_DETECT_MODE)
        except Exception as e:
            logger.warning("高潮检测失败，回退完整播放: %s", e)
            mode = "full"
            chorus_range = None

    # 6. 字幕样式：模板 font 配置优先（如日语模板锁定日语字体）；
    #    模板未指定字体时，标题/歌词含假名则自动回退日语字体，
    #    避免日语歌曲用中文字体渲染假名出现豆腐块。
    import json as _json
    from app.core.config import settings as _settings
    from app.services.render.compose import style_from_layout
    from app.services.render.fonts import contains_kana

    style, font_explicit = style_from_layout(None, ratio)
    tpl_id = payload.get("template_id")
    if tpl_id:
        async with db_session() as s:
            tpl = await s.get(Template, tpl_id)
        if tpl:
            try:
                layout = _json.loads(tpl.layout_json or "{}")
            except (ValueError, TypeError):
                layout = {}
            style, font_explicit = style_from_layout(layout, ratio)
            if font_explicit:
                logger.info(
                    "[render_clip %s] 模板「%s」指定字体: %s",
                    job_id, tpl.name, style.fontname,
                )

    if not font_explicit:
        sample = f"{title} {artist}"
        if lyrics:
            sample += " " + " ".join(ln.text for ln in lyrics.lines[:50])
        if contains_kana(sample):
            style.fontname = _settings.JP_FONT_FAMILY
            logger.info(
                "[render_clip %s] 检测到假名，自动使用日语字体: %s",
                job_id, style.fontname,
            )

    # 7. 合成
    await task_manager.update_progress(job_id, 0.12, "开始合成")
    compose_input = ComposeInput(
        audio_path=audio_path,
        lyrics=lyrics,
        lrc_path=lrc_path if lyrics is None else None,
        title=title,
        artist=artist,
        background_path=bg_path,
        ratio=ratio,
        mode=mode,
        chorus_range=chorus_range,
        style=style,
    )
    res = await compose_clip(compose_input, out_path, on_progress=on_progress)
    if not res.success:
        raise RuntimeError(f"合成失败: {res.error}")

    await task_manager.update_progress(job_id, 0.98, "生成缩略图")

    # 8. 生成缩略图（取第 2 秒）
    thumb_path = None
    try:
        from app.tasks.ffmpeg import run_ffmpeg
        thumb_dir = media_subdir("thumbnails")
        thumb_path = thumb_dir / f"{out_path.stem}.jpg"
        await run_ffmpeg(
            ["-ss", "2", "-i", str(out_path), "-frames:v", "1",
             "-vf", "scale=480:-1", "-q:v", "3", str(thumb_path)],
            label="thumbnail",
        )
    except Exception as e:
        logger.warning("缩略图生成失败: %s", e)
        thumb_path = None

    # 更新 Clip 缩略图
    if clip_id and thumb_path and thumb_path.exists():
        async with db_session() as s:
            await s.execute(
                sa.update(Clip)
                .where(Clip.id == clip_id)
                .values(thumbnail_path=str(thumb_path))
            )
            await s.commit()

    await task_manager.update_progress(job_id, 1.0, "完成")
    return {
        "path": res.output_path,
        "duration": res.duration,
        "width": res.width,
        "height": res.height,
        "thumbnail": str(thumb_path) if thumb_path else None,
    }


def register() -> None:
    from app.models.job import JOB_RENDER_CLIP
    task_manager.register(JOB_RENDER_CLIP, render_clip)
