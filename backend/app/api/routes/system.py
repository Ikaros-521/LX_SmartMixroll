"""系统状态路由：编码器、版本、本地文件打开等。"""
from __future__ import annotations

import os
import platform
import subprocess
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.config import settings
from app.services.render.hwaccel import get_encoder

router = APIRouter(prefix="/system", tags=["system"])


class OpenPathRequest(BaseModel):
    path: str
    select_in_folder: bool = False


def _is_safe_path(path: str) -> bool:
    """安全校验：只允许打开 media_dir 内的路径，防止目录穿越。"""
    try:
        p = Path(path).resolve()
        media_root = settings.media_dir.resolve()
        return str(p).startswith(str(media_root))
    except Exception:
        return False


@router.get("/encoder")
async def encoder_info() -> dict:
    """当前视频编码器状态。"""
    enc = get_encoder()
    return {
        "video_encoder": enc.video_encoder,
        "is_hardware": enc.is_hardware,
        "preset": enc.preset,
        "name": enc.name,
        "reason": enc.reason,
    }


@router.post("/open-path")
async def open_local_path(req: OpenPathRequest) -> dict:
    """在资源管理器 / Finder 中打开本地文件或文件夹。

    仅当前后端在同一台机器时有效（即桌面端本地部署场景）。
    为安全起见仅允许打开 media_dir 内的路径。
    """
    if not req.path:
        raise HTTPException(400, "路径不能为空")
    if not _is_safe_path(req.path):
        raise HTTPException(403, "路径不在允许的媒体目录内")

    p = Path(req.path)
    target = p if p.exists() else p.parent

    system = platform.system()
    try:
        if system == "Windows":
            if req.select_in_folder and target.is_file():
                # /select, 打开文件夹并选中该文件
                subprocess.Popen(["explorer", "/select,", str(target)])
            else:
                if target.is_file():
                    target = target.parent
                os.startfile(str(target))  # type: ignore[attr-defined]
        elif system == "Darwin":
            if req.select_in_folder and target.is_file():
                subprocess.Popen(["open", "-R", str(target)])
            else:
                subprocess.Popen(["open", str(target)])
        else:
            if target.is_file():
                target = target.parent
            subprocess.Popen(["xdg-open", str(target)])
        return {"ok": True, "opened": str(target)}
    except Exception as e:
        raise HTTPException(500, f"打开失败: {type(e).__name__}: {e}")
