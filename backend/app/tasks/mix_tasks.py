"""混排拼接任务处理函数。

阶段 0 占位，阶段 2 接入真实 concat + xfade。
"""
from __future__ import annotations

from typing import Any

from app.core.logging import get_logger
from app.tasks.task_manager import task_manager

logger = get_logger(__name__)


async def render_mix(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """混排并合成长视频。

    payload:
      - project_id: MixProject.id
    """
    project_id = payload["project_id"]
    logger.info("[render_mix %s] project=%s", job_id, project_id)

    # 阶段 0 占位
    # TODO 阶段2:
    #   1. 读 MixProject.rule_json，调 mixer 生成 MixItem 列表
    #   2. 校验各 Clip 同 ratio
    #   3. ffmpeg concat demuxer 拼接（或 xfade 转场）
    #   4. 落库 output_path / total_duration
    await task_manager.update_progress(job_id, 0.3, "骨架实现：阶段 2 接入混排引擎")
    return {
        "project_id": project_id,
        "note": "阶段 0 占位实现",
    }


def register() -> None:
    from app.models.job import JOB_RENDER_MIX
    task_manager.register(JOB_RENDER_MIX, render_mix)
