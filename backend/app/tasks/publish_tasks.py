"""发布素材生成任务：AI 发布信息 + 封面拼图。

沿用 TaskManager：异步执行 + update_progress + 自动 SSE 推送。
两个任务都接收 payload={"project_id": ...}，把结果写回 MixProject。
"""
from __future__ import annotations

import json
from typing import Any

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.logging import get_logger
from app.db.session import db_session
from app.models import Clip, MixItem, MixProject, Song
from app.models.job import JOB_GENERATE_COVER, JOB_GENERATE_PUBLISH_INFO
from app.services.publish import generate_covers, generate_publish_info
from app.tasks.task_manager import task_manager

logger = get_logger(__name__)


async def _load_project_clips(project_id: str) -> tuple[MixProject | None, list[Clip]]:
    """读取项目及其已落库的片段（按 order 排序，带 song 关系）。

    用外连接（MixItem 是子表，Clip 可能因历史删除而缺失），
    过滤掉 clip 不存在的悬空 MixItem。
    """
    async with db_session() as s:
        proj = await s.get(MixProject, project_id)
        if not proj:
            return None, []
        # left join：MixItem 必有，Clip 可能被删。clip.id is not None 过滤悬空项
        rows = (
            await s.execute(
                select(MixItem, Clip)
                .outerjoin(Clip, MixItem.clip_id == Clip.id)
                .where(MixItem.project_id == project_id)
                .order_by(MixItem.order)
                .options(selectinload(Clip.song))
            )
        ).all()
        clips = [clip for _, clip in rows if clip is not None and clip.path]
    return proj, clips


async def generate_publish_info_task(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """生成标题/简介/标签并写回 MixProject。

    payload: {"project_id": ...}
    """
    project_id = payload["project_id"]
    logger.info("[publish_info %s] project=%s", job_id, project_id)

    await task_manager.update_progress(job_id, 0.05, "读取项目片段")
    proj, clips = await _load_project_clips(project_id)
    if not proj:
        raise ValueError(f"项目不存在: {project_id}")

    # 收集歌曲信息供 LLM
    songs = []
    for c in clips:
        if c.song:
            songs.append({
                "title": c.song.title,
                "artist": c.song.artist,
                "style": c.song.style,
            })
    # 若项目没有已落库片段（比如自定义选片但还没生成），至少能基于项目名兜底
    if not songs:
        songs = [{"title": "未知歌曲", "artist": "", "style": ""}]

    await task_manager.update_progress(job_id, 0.2, "调用 AI 生成文案")
    info = await generate_publish_info(proj.name or "音乐混排", songs)

    # 落库
    async with db_session() as s:
        await s.execute(
            sa.update(MixProject).where(MixProject.id == project_id).values(
                publish_title=info.title or None,
                publish_description=info.description or None,
                publish_tags_json=json.dumps(info.tags, ensure_ascii=False) if info.tags else None,
            )
        )
        await s.commit()

    await task_manager.update_progress(job_id, 1.0, "文案生成完成")
    result = {
        "title": info.title,
        "description": info.description,
        "tags": info.tags,
    }
    if info.error:
        result["warning"] = info.error
    return result


async def generate_cover_task(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """生成横屏/竖屏封面并写回 MixProject。

    payload: {"project_id": ...}
    """
    project_id = payload["project_id"]
    logger.info("[cover %s] project=%s", job_id, project_id)

    await task_manager.update_progress(job_id, 0.02, "读取项目片段")
    proj, clips = await _load_project_clips(project_id)
    if not proj:
        raise ValueError(f"项目不存在: {project_id}")
    if not clips:
        raise ValueError("项目没有片段，请先生成混排视频")

    # 进度回调（cover_builder 的 on_progress 是同步的，用 run_coroutine 调度）
    import asyncio
    main_loop = asyncio.get_running_loop()

    def on_prog(p: float, msg: str = "") -> None:
        asyncio.run_coroutine_threadsafe(
            task_manager.update_progress(job_id, p, msg or "生成封面中"),
            main_loop,
        )

    res = await generate_covers(proj, clips, on_progress=on_prog)
    if not res.success:
        raise RuntimeError(f"封面生成失败: {res.error}")

    # 落库
    async with db_session() as s:
        await s.execute(
            sa.update(MixProject).where(MixProject.id == project_id).values(
                cover_landscape_path=res.landscape_path,
                cover_portrait_path=res.portrait_path,
                cover_ratio_4_3_path=res.ratio_4_3_path,
            )
        )
        await s.commit()

    await task_manager.update_progress(job_id, 1.0, "封面生成完成")
    return {
        "cover_landscape_path": res.landscape_path,
        "cover_portrait_path": res.portrait_path,
        "cover_ratio_4_3_path": res.ratio_4_3_path,
    }


def register() -> None:
    task_manager.register(JOB_GENERATE_PUBLISH_INFO, generate_publish_info_task)
    task_manager.register(JOB_GENERATE_COVER, generate_cover_task)
