"""媒体文件服务：流式返回视频/图片/缩略图，支持 Range（视频拖动）。

仅本地单机使用，通过 query 参数 path 指定文件。
"""
from __future__ import annotations

import mimetypes
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from app.core.config import settings

router = APIRouter(prefix="/media", tags=["media"])

# 允许访问的根目录（防止目录穿越）
_ALLOWED_ROOTS = [
    str(settings.media_dir.resolve()),
]


def _is_safe(path: str) -> bool:
    """检查路径是否在允许的媒体目录内。"""
    try:
        p = Path(path).resolve()
        for root in _ALLOWED_ROOTS:
            if str(p).startswith(root):
                return True
    except Exception:
        pass
    return False


@router.get("/file")
async def serve_file(
    path: str = Query(..., description="文件的本地绝对路径"),
    download: bool = Query(False, description="是否作为下载附件"),
):
    """流式返回媒体文件，支持视频拖动（Range）。"""
    if not path or not os.path.exists(path):
        raise HTTPException(404, "文件不存在")
    if not _is_safe(path):
        raise HTTPException(403, "路径不在允许的媒体目录内")

    mime, _ = mimetypes.guess_type(path)
    if mime is None:
        mime = "application/octet-stream"

    filename = Path(path).name
    return FileResponse(
        path,
        media_type=mime,
        filename=filename if download else None,
        content_disposition_type="attachment" if download else "inline",
    )
