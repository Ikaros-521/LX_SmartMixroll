"""封面片头生成：把封面图合成一段「静态展示 + 结尾淡出」的短开场视频。

合成的片头自包含以下两条流：
  - 视频流：封面图 loop 到 `duration` 秒，scale+crop 到目标分辨率，
            结尾 `fade_out_dur` 秒淡出（淡出后硬接第一个正片片段）。
  - 音频流：全程静音轨。

音频刻意不取首段片段，避免与第一个正片片段衔接时出现前 N 秒音频重复。
成品 intro.mp4 作为最终视频的前 N 秒，由 concat_clips 拼到正片最前面。
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from app.core.logging import get_logger
from app.services.render.ffmpeg_args import audio_encode_args, video_encode_args
from app.tasks.ffmpeg import run_ffmpeg

logger = get_logger(__name__)


async def build_intro(
    cover_path: str,
    out_path: Path,
    w: int,
    h: int,
    duration: float = 2.0,
    fade_out_dur: float = 0.4,
    *,
    label: str = "intro",
) -> Optional[str]:
    """生成封面片头视频（纯静音）。

    参数:
      cover_path:    封面图路径（jpg）
      out_path:      输出 intro.mp4 路径
      w, h:          目标分辨率（与正片一致）
      duration:      片头总时长（秒）
      fade_out_dur:  片头结尾视频淡出时长（秒）

    返回输出文件路径字符串；失败返回 None。
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if duration <= 0:
        logger.warning("[%s] 片头时长 <= 0，跳过生成", label)
        return None

    # 淡出开始时间（不能超过总时长）
    fade_out_dur = max(0.0, min(fade_out_dur, duration * 0.5))
    fade_out_st = max(0.0, duration - fade_out_dur)

    # 视频滤镜：封面图缩放裁剪到目标尺寸 + 结尾淡出
    vf = (
        f"scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},fps=30,format=yuv420p,"
        f"fade=t=out:st={fade_out_st:.3f}:d={fade_out_dur:.3f}"
    )

    # 音频：全程静音轨（不引入首段音频，避免与正片开头重复）
    args = [
        "-loop", "1", "-i", str(cover_path),
        "-f", "lavfi", "-t", f"{duration:.3f}",
        "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
        "-filter_complex", f"[0:v]{vf}[v]",
        "-map", "[v]", "-map", "1:a",
        "-t", f"{duration:.3f}",
        *video_encode_args(),
        *audio_encode_args(),
        "-shortest",
        "-movflags", "+faststart",
        str(out_path),
    ]
    res = await run_ffmpeg(args, total_duration=duration, label=label)
    if res.success and out_path.exists():
        logger.info("[%s] 片头生成成功: %s", label, out_path)
        return str(out_path)

    logger.error("[%s] 片头生成失败: %s", label, res.error_message())
    return None
