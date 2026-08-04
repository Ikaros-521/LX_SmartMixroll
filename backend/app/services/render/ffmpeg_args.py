"""FFmpeg 编码参数构建工具。

统一所有合成/拼接处的编码器选择，避免散落多处。
"""
from __future__ import annotations

from app.services.render.hwaccel import get_encoder


def video_encode_args(bitrate: str | None = None) -> list[str]:
    """返回视频编码相关的 ffmpeg 参数（-c:v -preset -b:v -pix_fmt）。

    自动选择 NVENC/CPU，bitrate 默认用 config。
    """
    enc = get_encoder()
    br = bitrate or __import__("app.core.config", fromlist=["settings"]).settings.DEFAULT_VIDEO_BITRATE
    args = ["-c:v", enc.video_encoder, "-preset", enc.preset, "-b:v", br, "-pix_fmt", "yuv420p"]
    # NVENC 推荐加 -tune ll（低延迟）和 -rc（码率控制）提升稳定性
    if enc.is_hardware and "nvenc" in enc.video_encoder:
        args += ["-tune", "ll", "-rc", "vbr"]
    return args


def audio_encode_args() -> list[str]:
    """返回音频编码参数。"""
    return ["-c:a", "aac", "-b:a", "192k"]


def hwaccel_decode_args() -> list[str]:
    """返回硬件解码参数（放在 -i 之前）。

    NVENC 可用时用 cuda 解码加速；不可用则返回空。
    """
    enc = get_encoder()
    if enc.is_hardware and "nvenc" in enc.video_encoder:
        return ["-hwaccel", "cuda", "-hwaccel_output_format", "nv12"]
    return []
