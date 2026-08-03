"""单首合成任务处理函数。

阶段 0 放骨架，阶段 1 接入真实 FFmpeg 合成管线。
"""
from __future__ import annotations

from typing import Any

from app.core.logging import get_logger
from app.tasks.task_manager import task_manager

logger = get_logger(__name__)


async def render_clip(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """合成单首音乐视频。

    payload:
      - song_id
      - wallpaper_id (可选)
      - template_id (可选，默认模板)
      - ratio: "16:9" / "9:16"
      - mode: "full" / "high_chorus"
    """
    song_id = payload["song_id"]
    ratio = payload.get("ratio", "16:9")
    mode = payload.get("mode", "full")

    logger.info("[render_clip %s] song=%s ratio=%s mode=%s", job_id, song_id, ratio, mode)

    # 阶段 0 占位
    # TODO 阶段1:
    #   1. 取 Song(音频+LRC)、Wallpaper、Template
    #   2. 用 ass_builder 渲染 ASS 字幕
    #   3. 调 ffmpeg_wrapper 合成 MP4 (壁纸循环 + 字幕烧录 + 标题/进度条)
    #   4. 落库 Clip
    for i in range(1, 6):
        await task_manager.update_progress(job_id, i / 6, f"骨架步骤 {i}/5")
    return {
        "song_id": song_id,
        "ratio": ratio,
        "mode": mode,
        "note": "阶段 0 占位实现，阶段 1 接入真实合成",
    }


def register() -> None:
    from app.models.job import JOB_RENDER_CLIP
    task_manager.register(JOB_RENDER_CLIP, render_clip)
