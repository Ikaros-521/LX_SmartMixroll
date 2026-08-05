"""混排拼接任务处理函数。"""
from __future__ import annotations

import datetime as dt
import json
import uuid
from typing import Any

import asyncio
import sqlalchemy as sa

from app.core.config import media_subdir
from app.core.logging import get_logger
from app.db.session import db_session
from app.models import Clip, MixItem, MixProject, Song
from app.models.job import JOB_RENDER_MIX
from app.services.mix import MixRule, concat_clips, select_clips, total_duration
from app.tasks.task_manager import task_manager

logger = get_logger(__name__)


async def render_mix(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """混排并合成长视频。

    payload:
      - project_id: MixProject.id
    """
    project_id = payload["project_id"]
    logger.info("[render_mix %s] project=%s", job_id, project_id)

    # 标记项目进入 rendering
    async with db_session() as s:
        await s.execute(
            sa.update(MixProject).where(MixProject.id == project_id)
            .values(status="rendering", error=None)
        )
        await s.commit()

    try:
        result = await _do_render(job_id, project_id)
    except Exception as e:
        import traceback
        err = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
        logger.exception("[render_mix %s] 失败", job_id)
        async with db_session() as s:
            await s.execute(
                sa.update(MixProject).where(MixProject.id == project_id)
                .values(status="error", error=err[:1000])
            )
            await s.commit()
        raise

    # 更新项目
    async with db_session() as s:
        await s.execute(
            sa.update(MixProject).where(MixProject.id == project_id).values(
                status="ready",
                output_path=result["output_path"],
                total_duration=result["duration"],
                clip_count=result["clip_count"],
                error=None,
            )
        )
        await s.commit()

    return result


async def _do_render(job_id: str, project_id: str) -> dict[str, Any]:
    """实际混排逻辑。"""
    # 1. 读项目 + 规则
    async with db_session() as s:
        proj = await s.get(MixProject, project_id)
        if not proj:
            raise ValueError(f"项目不存在: {project_id}")
        rule_dict = json.loads(proj.rule_json) if proj.rule_json else {}
        rule = MixRule.from_dict(rule_dict)
        # 项目级 ratio 作为默认筛选 ratio
        if not rule.ratio:
            rule.ratio = proj.ratio

    await task_manager.update_progress(job_id, 0.05, "筛选片段")

    # 2. 选片
    async with db_session() as s:
        selected = await select_clips(s, rule, seed=hash(project_id) & 0xFFFFFFFF)

    if not selected:
        raise ValueError(
            "没有匹配的已就绪片段。请先在「曲库」导入歌曲并在「片段」合成（宽高比需与项目一致）。"
        )

    logger.info("[render_mix %s] 选中 %d 个片段", job_id, len(selected))
    await task_manager.update_progress(
        job_id, 0.1, f"选中 {len(selected)} 个片段"
    )

    # 3. 落 MixItem（先清旧）
    async with db_session() as s:
        await s.execute(
            sa.delete(MixItem).where(MixItem.project_id == project_id)
        )
        for sel in selected:
            s.add(MixItem(
                project_id=project_id,
                clip_id=sel.clip.id,
                order=sel.order,
                transition=sel.transition,
            ))
        await s.commit()

    # 4. 拼接
    out_dir = media_subdir("outputs")
    name_base = (proj.name or "mix")[:20]
    for ch in '<>:"/\\|?*':
        name_base = name_base.replace(ch, "_")
    out_path = out_dir / f"{name_base}_{rule.ratio.replace(':', 'x')}_{uuid.uuid4().hex[:6]}.mp4"

    # 拼接回调会在 ffmpeg 子线程里跑，提前捕获主事件循环以安全调度协程。
    main_loop = asyncio.get_running_loop()

    def on_prog(p: float, msg: str = "") -> None:
        # on_prog 是同步回调（在 ffmpeg 子线程里跑），用 run_coroutine_threadsafe
        # 把协程安全地调度回主事件循环，避免「coroutine was never awaited」。
        asyncio.run_coroutine_threadsafe(
            task_manager.update_progress(job_id, 0.1 + p * 0.88, msg or "拼接中"),
            main_loop,
        )

    res = await concat_clips(
        selected, out_path,
        transition=rule.transition,
        transition_dur=rule.transition_duration,
        on_progress=on_prog,
    )
    if not res.success:
        raise RuntimeError(f"拼接失败: {res.error}")

    await task_manager.update_progress(job_id, 1.0, "完成")
    return {
        "output_path": res.output_path,
        "duration": res.duration,
        "clip_count": res.clip_count,
    }


def register() -> None:
    task_manager.register(JOB_RENDER_MIX, render_mix)
