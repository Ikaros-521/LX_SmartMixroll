"""发布素材生成任务：AI 发布信息 + 封面拼图。

沿用 TaskManager：异步执行 + update_progress + 自动 SSE 推送。
- generate_publish_info_task：生成标题/简介/标签
- generate_cover_task：生成三版封面
- publish_task：一键发布到视频平台（当前 bilibili），拉起浏览器自动化子进程

后两者接收 payload={"project_id": ...}，把结果写回 MixProject。
publish_task 还接收 platform/account/headless 等参数。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.logging import get_logger
from app.db.session import db_session
from app.models import Clip, MixItem, MixProject, PublishTask, Song
from app.models.job import JOB_GENERATE_COVER, JOB_GENERATE_PUBLISH_INFO, JOB_PUBLISH
from app.services.publish import generate_covers, generate_publish_info
from app.services.publish.browser.types import PublishItem, PublishTaskPayload
from app.services.publish.runner import start_worker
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


async def _resolve_video_abs_path(path_str: str | None) -> str | None:
    """把 output_path（可能是相对 media_dir 的路径）解析为绝对路径。

    发布任务需把绝对路径传给浏览器自动化子进程（set_input_files 要绝对路径）。
    """
    if not path_str:
        return None
    p = Path(path_str)
    if not p.is_absolute():
        p = (settings.media_dir / p).resolve()
    return str(p) if p.is_file() else str(p)


async def publish_task(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """一键发布混排视频到视频平台（当前 bilibili）。

    payload: {
        "project_id": ...,          # 混排项目（视频+发布信息+封面来源）
        "platform": "bilibili",     # 目标平台
        "account": "main",          # 账号标识
        "headless": True,           # 是否无头
        # 可选覆盖项（不传则从 MixProject 读已生成的内容）：
        "title": ..., "description": ..., "tags": [...], "cover_path": ...,
    }

    流程：读 MixProject → 构造 PublishItem → runner 拉子进程 → 进度转发 → 落库 PublishTask。
    """
    import asyncio

    from app.services.publish.runner import cancel as runner_cancel

    project_id = payload["project_id"]
    platform = payload.get("platform", "bilibili")
    account = payload.get("account", "main")
    headless = payload.get("headless", True)

    logger.info("[publish %s] project=%s platform=%s account=%s", job_id, project_id, platform, account)

    await task_manager.update_progress(job_id, 0.02, "读取项目发布素材")

    async with db_session() as s:
        proj = await s.get(MixProject, project_id)
        if not proj:
            raise ValueError(f"项目不存在: {project_id}")
        if not proj.output_path:
            raise ValueError("项目还没有合成视频，无法发布")

        video_path = await _resolve_video_abs_path(proj.output_path)
        if not video_path or not Path(video_path).is_file():
            raise ValueError(f"视频文件不存在: {proj.output_path}")

        # 发布素材：优先用 payload 覆盖，否则读 MixProject 已生成内容
        title = payload.get("title") or proj.publish_title or proj.name or ""
        description = payload.get("description") or proj.publish_description or ""
        tags_raw = payload.get("tags")
        if tags_raw is None:
            tags = json.loads(proj.publish_tags_json) if proj.publish_tags_json else []
        else:
            tags = list(tags_raw)
        # 封面：优先横屏（B站投稿页是横屏场景）
        cover_path = payload.get("cover_path") or proj.cover_landscape_path or None

    # 构造发布项
    item = PublishItem(
        platform=platform,
        account=account,
        title=title,
        description=description,
        tags=tags,
        cover_path=cover_path,
    )
    items_json = json.dumps([item.to_dict()], ensure_ascii=False)

    # 落库 PublishTask 记录（pending → running → succeeded/failed）
    pub_task = PublishTask(
        video_path=video_path,
        video_name=Path(video_path).name,
        mix_project_id=project_id,
        items_json=items_json,
        status="running",
    )
    async with db_session() as s:
        s.add(pub_task)
        await s.commit()
        await s.refresh(pub_task)
        pub_task_id = pub_task.id

    # 从 settings 单例取超时（settings_store 启动/更新时已回写 DB 值）
    timeouts = {
        "goto": settings.PUBLISH_TIMEOUT_GOTO,
        "login_scan": settings.PUBLISH_TIMEOUT_LOGIN_SCAN,
        "upload": settings.PUBLISH_TIMEOUT_UPLOAD,
        "publish_btn": settings.PUBLISH_TIMEOUT_PUBLISH_BTN,
        "selector": settings.PUBLISH_TIMEOUT_SELECTOR,
    }
    payload_obj = PublishTaskPayload(
        task_id=pub_task_id,
        video_path=video_path,
        items=[item],
        headless=headless,
        timeouts=timeouts,
    )

    # 进度/完成回调：worker stdout → task_manager 进度 + PublishTask 落库
    async def _on_progress(tid: str, prog: dict) -> None:
        pct = prog.get("pct")
        msg = prog.get("message") or prog.get("log") or ""
        if pct is not None:
            await task_manager.update_progress(job_id, (int(pct) / 100.0), msg)
        async with db_session() as s:
            # 先读现有 log 再拼接（并发度低，单发布任务串行，足够安全）
            existing = await s.get(PublishTask, tid)
            new_log = (existing.log if existing and existing.log else "") + (msg + "\n" if msg else "")
            await s.execute(
                sa.update(PublishTask).where(PublishTask.id == tid).values(
                    progress_json=json.dumps(prog, ensure_ascii=False),
                    progress_pct=int(pct) if pct is not None else 0,
                    log=new_log,
                )
            )
            await s.commit()

    final_status = "failed"
    final_result: dict | None = None

    async def _on_complete(tid: str, status: str, result: dict | None) -> None:
        nonlocal final_status, final_result
        final_status = status
        final_result = result
        async with db_session() as s:
            await s.execute(
                sa.update(PublishTask).where(PublishTask.id == tid).values(
                    status=status,
                    result_json=json.dumps(result, ensure_ascii=False) if result else None,
                )
            )
            await s.commit()
        await task_manager.update_progress(
            job_id, 1.0,
            "发布成功" if status == "succeeded" else f"发布结束：{status}",
        )

    try:
        await start_worker(payload_obj, on_progress=_on_progress, on_complete=_on_complete)
    except asyncio.CancelledError:
        # task_manager.cancel 触发：kill 子进程并标记取消
        runner_cancel(pub_task_id)
        async with db_session() as s:
            await s.execute(
                sa.update(PublishTask).where(PublishTask.id == pub_task_id).values(
                    status="cancelled",
                )
            )
            await s.commit()
        raise

    # 汇总返回
    item_results = (final_result or {}).get("items", [])
    item0 = item_results[0] if item_results else {}
    success = final_status == "succeeded" and item0.get("status") == "success"
    return {
        "success": success,
        "publish_task_id": pub_task_id,
        "status": final_status,
        "platform": platform,
        "account": account,
        "message": item0.get("message", ""),
        "url": item0.get("url"),
    }


def register() -> None:
    task_manager.register(JOB_GENERATE_PUBLISH_INFO, generate_publish_info_task)
    task_manager.register(JOB_GENERATE_COVER, generate_cover_task)
    task_manager.register(JOB_PUBLISH, publish_task)