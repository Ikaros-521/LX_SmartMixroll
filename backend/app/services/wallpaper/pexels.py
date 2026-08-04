"""Pexels 素材源（图片 + 视频）。

一个 API Key 同时覆盖图片搜索（https://api.pexels.com/v1/search）
和视频搜索（https://api.pexels.com/videos/search）。鉴权用 Authorization 头。

合规说明：Pexels 内容遵循 Pexels License（https://www.pexels.com/license/），
本工具仅用于个人学习与本地使用。
"""
from __future__ import annotations

from typing import Optional

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.services.wallpaper.base import MaterialMeta

logger = get_logger(__name__)

PHOTO_API = "https://api.pexels.com/v1/search"
VIDEO_API = "https://api.pexels.com/videos/search"

TIMEOUT = 20.0

# 视频质量优先级（数字越小越优先）
_VIDEO_QUALITY_ORDER = {"uhd": 0, "fhd": 1, "hd": 2, "sd": 3}
# 前端方向映射到 Pexels 的 orientation 取值
_ORIENT_MAP = {
    "all": None,
    "horizontal": "landscape",
    "vertical": "portrait",
}


def is_configured() -> bool:
    return bool(settings.PEXELS_API_KEY)


async def search(
    keyword: str,
    media_type: str = "image",
    limit: int = 20,
    orientation: Optional[str] = None,
) -> list[MaterialMeta]:
    """搜索 Pexels 素材。

    media_type: "image" 或 "video"。
    orientation: "all" / "horizontal" / "vertical"（映射到 Pexels 的
    landscape / portrait；视频搜索不支持 orientation，会忽略）。
    """
    key = settings.PEXELS_API_KEY
    is_video = media_type == "video"
    base = VIDEO_API if is_video else PHOTO_API
    headers = {"Authorization": key}

    params: dict[str, str | int] = {
        "query": keyword,
        "per_page": max(3, min(int(limit), 80)),
        "page": 1,
    }
    if not is_video:
        orient = _ORIENT_MAP.get(orientation or "all")
        if orient:
            params["orientation"] = orient

    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as cli:
            resp = await cli.get(base, params=params, headers=headers)
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPStatusError as e:
        logger.warning("[pexels] 搜索失败 status=%s: %s", e.response.status_code, e)
        raise RuntimeError(f"Pexels 搜索失败: HTTP {e.response.status_code}") from e
    except Exception as e:  # noqa: BLE001
        logger.warning("[pexels] 搜索异常: %s", e)
        raise RuntimeError(f"Pexels 搜索失败: {e}") from e

    if is_video:
        videos = data.get("videos") or []
        return [_parse_video_hit(v) for v in videos]
    photos = data.get("photos") or []
    return [_parse_photo_hit(p) for p in photos]


def _parse_photo_hit(hit: dict) -> MaterialMeta:
    src = hit.get("src") or {}
    alt = hit.get("alt") or ""
    tags = [t for t in alt.replace(",", " ").split() if t][:5]
    return MaterialMeta(
        source="pexels",
        source_id=f"image:{hit.get('id')}",
        media_type="image",
        url=src.get("large") or src.get("original") or "",
        cover_url=src.get("tiny") or src.get("small") or "",
        width=int(hit.get("width") or 0),
        height=int(hit.get("height") or 0),
        duration=None,
        tags=tags,
        theme=tags[0] if tags else None,
    )


def _pick_pexels_video_file(video: dict) -> tuple[str, int, int]:
    """从 video_files 中挑一个 mp4（优先 fhd/hd/sd）。返回 (link, width, height)。"""
    files = video.get("video_files") or []
    mp4s = [f for f in files if (f.get("file_type") or "").lower() == "video/mp4" and f.get("link")]
    if not mp4s:
        # 没有 mp4 时退而求其次取任意带 link 的
        mp4s = [f for f in files if f.get("link")]
    if not mp4s:
        return "", 0, 0
    mp4s.sort(key=lambda f: _VIDEO_QUALITY_ORDER.get((f.get("quality") or "sd").lower(), 9))
    best = mp4s[0]
    return best["link"], int(best.get("width") or 0), int(best.get("height") or 0)


def _parse_video_hit(hit: dict) -> MaterialMeta:
    url, w, h = _pick_pexels_video_file(hit)
    thumb = hit.get("image") or ""
    # Pexels 视频无 tags，用摄影师/标题兜底，留空也行
    return MaterialMeta(
        source="pexels",
        source_id=f"video:{hit.get('id')}",
        media_type="video",
        url=url,
        cover_url=thumb,
        width=w or int(hit.get("width") or 0),
        height=h or int(hit.get("height") or 0),
        duration=float(hit.get("duration") or 0) or None,
        tags=[],
        theme=None,
    )
