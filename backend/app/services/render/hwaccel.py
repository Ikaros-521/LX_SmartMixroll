"""硬件加速（NVENC）探测与编码器选择。

策略：
1. 启动时用 ffmpeg 实际编码一小段视频验证 NVENC 可用性（不只看 -encoders 列表，
   因为驱动不匹配时列表里有但实际跑会失败）
2. 结果缓存到全局，供所有渲染模块查询
3. 默认优先 NVENC，失败/不支持自动降级 CPU (libx264)
4. 可通过 config 强制指定编码器

编码器选择规则：
- VIDEO_ENCODER 配置优先（auto/h264_nvenc/libx264/...）
- auto 时：NVENC 可用 → h264_nvenc (preset p4)；否则 libx264 (preset medium)
"""
from __future__ import annotations

import asyncio
import os
import tempfile
from dataclasses import dataclass
from typing import Optional

from app.core.config import settings
from app.core.logging import get_logger
from app.tasks.ffmpeg import run_ffmpeg

logger = get_logger(__name__)


@dataclass
class EncoderInfo:
    """编码器信息。"""
    video_encoder: str       # h264_nvenc / libx264 / ...
    is_hardware: bool        # 是否硬件编码
    preset: str              # 推荐预设
    name: str                # 友好名称
    reason: str = ""         # 选择原因（用于日志/前端展示）


# 全局缓存：None=未探测
_cached: Optional[EncoderInfo] = None


async def probe_nvenc() -> bool:
    """实际编码测试 NVENC 是否可用。

    用 lavfi 生成 1 秒测试视频，h264_nvenc 编码，成功则认为可用。
    """
    tmp = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False)
    tmp_path = tmp.name
    tmp.close()
    try:
        # 用极短的测试视频 + 最快预设快速验证
        args = [
            "-f", "lavfi", "-i", "color=c=black:s=320x240:d=0.5:r=30",
            "-c:v", "h264_nvenc",
            "-preset", "p1",       # 最快预设
            "-tune", "ll",         # 低延迟
            "-pix_fmt", "yuv420p",
            "-f", "mp4",
            "-y",
            tmp_path,
        ]
        res = await run_ffmpeg(args, total_duration=0.5, label="nvenc_probe")
        if res.success and os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
            return True
        return False
    except Exception as e:
        logger.debug("NVENC 探测异常: %s", e)
        return False
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


async def detect_encoder(force: Optional[str] = None) -> EncoderInfo:
    """探测并选择视频编码器。结果全局缓存。

    force: 强制使用的编码器名（auto/h264_nvenc/libx264/hevc_nvenc/...）
           为 None 时读 settings.VIDEO_ENCODER
    """
    global _cached
    if _cached is not None and force is None:
        return _cached

    mode = force or settings.VIDEO_ENCODER or "auto"

    # 显式指定非 auto 的编码器：直接用（不做探测，让 ffmpeg 报错）
    if mode not in ("auto", "nvenc"):
        reason = f"按配置使用 {mode}"
        is_hw = "nvenc" in mode or "qsv" in mode or "amf" in mode
        preset = settings.DEFAULT_PRESET
        # nvenc 系列用数字预设
        if "nvenc" in mode and not preset.startswith("p"):
            preset = "p4"
        info = EncoderInfo(
            video_encoder=mode, is_hardware=is_hw,
            preset=preset, name=_encoder_friendly_name(mode, True),
            reason=reason,
        )
        logger.info("视频编码器: %s (%s) — %s", info.video_encoder, info.name, info.reason)
        _cached = info
        return info

    # auto / nvenc：探测 NVENC
    nvenc_ok = await probe_nvenc()
    if nvenc_ok:
        info = EncoderInfo(
            video_encoder="h264_nvenc",
            is_hardware=True,
            preset="p4",  # NVENC 平衡预设（p1最快~p7最慢，p4 质量/速度平衡）
            name="NVIDIA NVENC (RTX GPU 硬件编码)",
            reason="NVENC 探测通过" if mode == "auto" else "强制 NVENC",
        )
    else:
        info = EncoderInfo(
            video_encoder="libx264",
            is_hardware=False,
            preset=settings.DEFAULT_PRESET,
            name="CPU libx264 (软件编码)",
            reason="NVENC 不可用，降级 CPU" if mode == "auto" else "NVENC 探测失败，强制 CPU",
        )

    logger.info("视频编码器: %s (%s) — %s", info.video_encoder, info.name, info.reason)
    _cached = info
    return info


def get_encoder() -> EncoderInfo:
    """获取已探测的编码器信息（同步）。未探测时返回 CPU 默认。"""
    if _cached is not None:
        return _cached
    return EncoderInfo(
        video_encoder="libx264", is_hardware=False,
        preset=settings.DEFAULT_PRESET, name="CPU libx264 (未探测)",
        reason="未执行探测",
    )


def reset_cache() -> None:
    """重置缓存（配置变更或重新探测时调用）。"""
    global _cached
    _cached = None


def _encoder_friendly_name(encoder: str, is_hw: bool) -> str:
    if "nvenc" in encoder:
        return "NVIDIA NVENC (硬件编码)"
    if "qsv" in encoder:
        return "Intel QSV (硬件编码)"
    if "amf" in encoder:
        return "AMD AMF (硬件编码)"
    if encoder == "libx264":
        return "CPU libx264 (软件编码)"
    if encoder == "libx265":
        return "CPU libx265 (软件编码)"
    return encoder
