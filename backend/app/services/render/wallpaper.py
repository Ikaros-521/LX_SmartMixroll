"""壁纸（视频背景）处理。

提供三种背景来源，按优先级：
1. 本地视频文件：直接循环使用
2. 本地图片：用 Ken Burns 效果（缓慢缩放/平移）生成动态视频
3. 无素材时：生成纯色渐变背景（保证管线始终可跑）

所有背景最终都统一成「可被 -stream_loop -1 循环的 mp4」。
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Optional

from app.core.config import media_subdir, settings
from app.core.logging import get_logger
from app.tasks.ffmpeg import probe_duration, run_ffmpeg

logger = get_logger(__name__)


# 双宽高比的分辨率
RESOLUTIONS = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
}


def _wallpaper_dir() -> Path:
    return media_subdir("wallpapers")


async def probe_is_video(path: str) -> bool:
    """判断文件是否为视频。"""
    ext = Path(path).suffix.lower()
    if ext in {".mp4", ".mkv", ".mov", ".webm", ".avi", ".flv", ".ts"}:
        return True
    return False


async def probe_is_image(path: str) -> bool:
    ext = Path(path).suffix.lower()
    return ext in {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


async def prepare_background(
    source_path: Optional[str],
    ratio: str,
    duration: float,
    out_dir: Path,
    *,
    label: str = "bg",
) -> tuple[Path, bool]:
    """把任意背景源转成可循环的 mp4。

    返回 (背景视频路径, is_loopable)。
    is_loopable=True 表示文件本身可被 -stream_loop -1 安全循环。
    """
    w, h = RESOLUTIONS.get(ratio, RESOLUTIONS["16:9"])
    out_dir.mkdir(parents=True, exist_ok=True)

    if source_path and os.path.exists(source_path):
        if await probe_is_video(source_path):
            return await _convert_video_bg(source_path, w, h, duration, out_dir, label)
        elif await probe_is_image(source_path):
            return await _image_to_kenburns(source_path, w, h, duration, out_dir, label)

    # 无素材：生成渐变背景
    logger.info("[%s] 无背景素材，生成渐变背景 %s %dx%d", label, ratio, w, h)
    return await _generate_gradient_bg(w, h, duration, out_dir, label), True


async def _convert_video_bg(
    src: str, w: int, h: int, duration: float, out_dir: Path, label: str
) -> tuple[Path, bool]:
    """视频背景：转码 + 缩放裁剪到目标分辨率 + 确保时长 >= duration。"""
    out = out_dir / f"{label}_bg.mp4"

    src_dur = await probe_duration(src)
    # 若源视频时长 >= 需求，直接转码（循环交给 ffmpeg -stream_loop）
    # 否则也转码，循环时仍由 -stream_loop 处理
    need_loop = (src_dur or 0) < duration

    vf = (
        f"scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},"
        f"fps={settings.DEFAULT_FPS},format=yuv420p"
    )
    args = [
        "-i", src,
        "-vf", vf,
        "-an",  # 背景不要原音轨
        "-c:v", "libx264",
        "-preset", settings.DEFAULT_PRESET,
        "-pix_fmt", "yuv420p",
        "-t", f"{max(duration, src_dur or duration):.2f}" if src_dur else f"{duration:.2f}",
        str(out),
    ]
    res = await run_ffmpeg(args, total_duration=src_dur, label=f"{label}/video_bg")
    if not res.success:
        raise RuntimeError(f"视频背景转码失败: {res.error_message()}")
    return out, True


async def _image_to_kenburns(
    src: str, w: int, h: int, duration: float, out_dir: Path, label: str
) -> tuple[Path, bool]:
    """图片 → Ken Burns 动态视频（缓慢缩放）。

    用 zoompan 滤镜实现：图片放大后缓慢平移/缩放。
    """
    out = out_dir / f"{label}_kenburns.mp4"

    # 先把图片放大到足够高分辨率（zoompan 在大图上效果更好）
    # 然后用 zoompan 做 30fps 缓慢推近
    fps = settings.DEFAULT_FPS
    frames = int(duration * fps)

    # zoompan: 从 1.0 缓慢放大到 1.15
    vf = (
        f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,"
        f"crop={w * 2}:{h * 2},"
        f"zoompan=z='min(zoom+0.0008,1.15)':d={frames}:s={w}x{h}:fps={fps},"
        f"format=yuv420p"
    )
    args = [
        "-loop", "1", "-i", src,
        "-vf", vf,
        "-t", f"{duration:.2f}",
        "-c:v", "libx264",
        "-preset", settings.DEFAULT_PRESET,
        "-pix_fmt", "yuv420p",
        "-an",
        str(out),
    ]
    res = await run_ffmpeg(args, total_duration=duration, label=f"{label}/kenburns")
    if not res.success:
        logger.warning("[%s] Ken Burns 生成失败，回退渐变背景: %s", label, res.error_message())
        return await _generate_gradient_bg(w, h, duration, out_dir, label), True
    return out, True


async def _generate_gradient_bg(
    w: int, h: int, duration: float, out_dir: Path, label: str
) -> Path:
    """生成一个深色渐变背景视频（始终可用，作为兜底）。"""
    out = out_dir / f"{label}_gradient.mp4"
    fps = settings.DEFAULT_FPS

    # 用 color 源 + 渐变效果。两个深色调，营造氛围。
    # 深蓝紫渐变，配合字幕观感不错
    vf = (
        f"format=yuv420p,"
        f"drawgradients=c0=0x1a1a2e:c1=0x16213e:c2=0x0f3460,"
        f"fps={fps}"
    )
    # drawgradients 在某些版本可能不可用，回退用 testsrc + 调色
    args = [
        "-f", "lavfi",
        "-i", f"color=c=0x1a1a2e:s={w}x{h}:d={duration:.2f}:r={fps}",
        "-vf", f"format=yuv420p,fade=t=in:st=0:d=1",
        "-c:v", "libx264",
        "-preset", settings.DEFAULT_PRESET,
        "-pix_fmt", "yuv420p",
        "-t", f"{duration:.2f}",
        str(out),
    ]
    res = await run_ffmpeg(args, total_duration=duration, label=f"{label}/gradient")
    if not res.success:
        raise RuntimeError(f"渐变背景生成失败: {res.error_message()}")
    return out
