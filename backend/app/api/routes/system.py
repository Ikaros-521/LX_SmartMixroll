"""系统状态路由：编码器、版本等。"""
from __future__ import annotations

from fastapi import APIRouter

from app.services.render.hwaccel import get_encoder

router = APIRouter(prefix="/system", tags=["system"])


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
