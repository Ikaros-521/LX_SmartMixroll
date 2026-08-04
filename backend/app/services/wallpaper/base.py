"""素材源共享定义：素材元数据、下载工具。

各具体源（pixabay / pexels）实现自己的 search()，统一产出 MaterialMeta。
下载是源无关的（只依赖 url），故放在这里共享。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional

import httpx

from app.core.logging import get_logger

logger = get_logger(__name__)

DL_TIMEOUT = 120.0


class ProviderNotConfigured(RuntimeError):
    """未配置对应素材源的 API Key。"""


@dataclass
class MaterialMeta:
    """统一的素材元数据（搜索 / 下载通用）。

    与前端 MaterialMeta 接口一一对应。source_id 形如 "image:123" / "video:456"，
    前缀用于区分同 id 的图/视频（各源图与视频 id 空间独立）。
    """
    source: str = "pixabay"
    source_id: str = ""              # 形如 "image:123" / "video:456"
    media_type: str = "image"        # image / video
    url: str = ""                    # 下载直链
    cover_url: str = ""              # 缩略图
    width: int = 0
    height: int = 0
    duration: Optional[float] = None  # 视频秒数；图片为 None
    tags: list[str] = field(default_factory=list)
    theme: Optional[str] = None      # 取首个 tag 作为主题

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "source_id": self.source_id,
            "media_type": self.media_type,
            "url": self.url,
            "cover_url": self.cover_url,
            "width": self.width,
            "height": self.height,
            "duration": self.duration,
            "tags": self.tags,
            "theme": self.theme,
        }


def guess_ext(url: str, media_type: str = "image") -> str:
    """从 url 推断扩展名；失败时按 media_type 兜底。"""
    u = (url or "").lower().split("?")[0]
    for ext in (".mp4", ".webm", ".mov", ".jpg", ".jpeg", ".png", ".webp"):
        if u.endswith(ext):
            return ext.lstrip(".")
    return "mp4" if media_type == "video" else "jpg"


async def download_file(url: str, dest: str) -> bool:
    """流式下载文件到本地。成功返回 True。

    各源的下载直链均为普通 HTTPS 文件，故实现与源无关。
    """
    try:
        async with httpx.AsyncClient(timeout=DL_TIMEOUT, follow_redirects=True) as cli:
            with open(dest, "wb") as f:
                async with cli.stream("GET", url) as resp:
                    resp.raise_for_status()
                    async for chunk in resp.aiter_bytes(65536):
                        f.write(chunk)
        # 校验：小于 1KB 视为无效
        if os.path.getsize(dest) < 1024:
            logger.warning("[material] 下载文件过小，可能无效: %s", dest)
            os.remove(dest)
            return False
        return True
    except Exception as e:  # noqa: BLE001
        logger.error("[material] 下载失败 %s: %s", (url or "")[:60], e)
        if os.path.exists(dest):
            os.remove(dest)
        return False
