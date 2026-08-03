"""爬取任务处理函数。

阶段 0 放骨架实现，阶段 1 接入真实 provider。
"""
from __future__ import annotations

from typing import Any

from app.core.logging import get_logger
from app.tasks.task_manager import TaskManager, task_manager

logger = get_logger(__name__)


async def crawl_songs(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """批量爬取歌曲。

    payload:
      - keyword: 搜索关键词
      - source: 音乐源
      - limit: 数量
      - download: 是否同时下载音频+歌词（默认 True）
    """
    keyword = payload.get("keyword", "")
    source = payload.get("source", "netease")
    limit = payload.get("limit", 20)
    download = payload.get("download", True)

    # 阶段 0 占位：阶段 1 接 provider
    logger.info(
        "[crawl_songs %s] keyword=%s source=%s limit=%s download=%s",
        job_id, keyword, source, limit, download,
    )

    # TODO 阶段1: 调用 app.services.providers 搜索入库，再逐首下载
    await task_manager.update_progress(job_id, 0.5, "骨架实现：阶段 1 接入真实 provider")

    return {
        "keyword": keyword,
        "source": source,
        "found": 0,
        "downloaded": 0,
        "note": "阶段 0 占位实现，阶段 1 接入真实音乐源",
    }


async def crawl_wallpapers(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """批量爬取壁纸。"""
    keyword = payload.get("keyword", "")
    source = payload.get("source", "pexels")
    limit = payload.get("limit", 20)

    logger.info(
        "[crawl_wallpapers %s] keyword=%s source=%s limit=%s", job_id, keyword, source, limit
    )
    await task_manager.update_progress(job_id, 0.5, "骨架实现：阶段 1 接入真实壁纸源")
    return {
        "keyword": keyword,
        "source": source,
        "found": 0,
        "note": "阶段 0 占位实现",
    }


def register() -> None:
    """注册到 TaskManager。"""
    from app.models.job import JOB_CRAWL_SONG, JOB_CRAWL_WALLPAPER
    task_manager.register(JOB_CRAWL_SONG, crawl_songs)
    task_manager.register(JOB_CRAWL_WALLPAPER, crawl_wallpapers)
