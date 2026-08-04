"""Pixabay 素材源（图片 + 视频）。

一个 API Key 同时覆盖图片搜索（https://pixabay.com/api/）
和视频搜索（https://pixabay.com/api/videos/）。

合规说明：Pixabay 内容遵循其内容许可（https://pixabay.com/service/terms/），
本工具仅用于个人学习与本地使用。
"""
from __future__ import annotations

from typing import Optional

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.services.wallpaper.base import MaterialMeta

logger = get_logger(__name__)

# 图片 / 视频接口基址
IMAGE_API = "https://pixabay.com/api/"
VIDEO_API = "https://pixabay.com/api/videos/"

TIMEOUT = 20.0

# 把前端方向映射到 Pixabay 的 orientation 取值
_ORIENT_MAP = {
    "all": "all",
    "horizontal": "horizontal",
    "vertical": "vertical",
}


def is_configured() -> bool:
    return bool(settings.PIXABAY_API_KEY)


async def search(
    keyword: str,
    media_type: str = "image",
    limit: int = 20,
    orientation: Optional[str] = None,
) -> list[MaterialMeta]:
    """搜索 Pixabay 素材。

    media_type: "image" 或 "video"。
    orientation: "all" / "horizontal" / "vertical"（仅图片有效，视频忽略）。
    """
    key = settings.PIXABAY_API_KEY
    is_video = media_type == "video"
    base = VIDEO_API if is_video else IMAGE_API

    params: dict[str, str | int] = {
        "key": key,
        "q": keyword,
        "per_page": max(3, min(int(limit), 200)),
        "safesearch": "true",
    }
    if is_video:
        params["video_type"] = "film"
    else:
        params["image_type"] = "photo"
        params["orientation"] = _ORIENT_MAP.get(orientation or "all", "all")

    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as cli:
            resp = await cli.get(base, params=params)
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPStatusError as e:
        logger.warning("[pixabay] 搜索失败 status=%s: %s", e.response.status_code, e)
        raise RuntimeError(f"Pixabay 搜索失败: HTTP {e.response.status_code}") from e
    except Exception as e:  # noqa: BLE001
        logger.warning("[pixabay] 搜索异常: %s", e)
        raise RuntimeError(f"Pixabay 搜索失败: {e}") from e

    hits = data.get("hits") or []
    if is_video:
        return [_parse_video_hit(h) for h in hits]
    return [_parse_image_hit(h) for h in hits]


def _split_tags(raw: str) -> list[str]:
    if not raw:
        return []
    return [t.strip() for t in raw.split(",") if t.strip()]


def _pick_thumbnail(hit: dict) -> str:
    """视频取缩略图（优先 large.thumbnail）。"""
    videos = hit.get("videos") or {}
    for key in ("large", "medium", "small", "tiny"):
        v = videos.get(key) or {}
        if v.get("thumbnail"):
            return v["thumbnail"]
    return ""


def _pick_video_url(hit: dict) -> tuple[str, int, int]:
    """视频取下载直链 + 宽高（优先 large，回退 medium → small → tiny）。"""
    videos = hit.get("videos") or {}
    for key in ("large", "medium", "small", "tiny"):
        v = videos.get(key) or {}
        url = v.get("url")
        if url:
            return url, int(v.get("width") or 0), int(v.get("height") or 0)
    return "", 0, 0


def _parse_image_hit(hit: dict) -> MaterialMeta:
    tags = _split_tags(hit.get("tags", ""))
    return MaterialMeta(
        source="pixabay",
        source_id=f"image:{hit.get('id')}",
        media_type="image",
        url=hit.get("largeImageURL") or hit.get("webformatURL") or "",
        cover_url=hit.get("previewURL") or "",
        width=int(hit.get("imageWidth") or hit.get("webformatWidth") or 0),
        height=int(hit.get("imageHeight") or hit.get("webformatHeight") or 0),
        duration=None,
        tags=tags,
        theme=tags[0] if tags else None,
    )


def _parse_video_hit(hit: dict) -> MaterialMeta:
    tags = _split_tags(hit.get("tags", ""))
    url, w, h = _pick_video_url(hit)
    return MaterialMeta(
        source="pixabay",
        source_id=f"video:{hit.get('id')}",
        media_type="video",
        url=url,
        cover_url=_pick_thumbnail(hit),
        width=w,
        height=h,
        duration=float(hit.get("duration") or 0) or None,
        tags=tags,
        theme=tags[0] if tags else None,
    )
