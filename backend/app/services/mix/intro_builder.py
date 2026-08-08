"""封面片头生成：把封面图合成一段「静态展示 + 结尾淡出」的短开场视频。

合成的片头自包含以下两条流：
  - 视频流：封面图 loop 到 `duration` 秒，scale+crop 到目标分辨率，
            结尾 `fade_out_dur` 秒淡出（淡出后硬接第一个正片片段）。
  - 音频流：取第一个正片片段的前 `duration` 秒音频，开头淡入；
            若源无音频则用静音轨兜底。

成品 intro.mp4 作为最终视频的前 N 秒，由 concat_clips 拼到正片最前面。
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from app.core.logging import get_logger
from app.services.render.ffmpeg_args import audio_encode_args, video_encode_args
from app.tasks.ffmpeg import run_ffmpeg

logger = get_logger(__name__)

# 首段音频淡入时长（秒），让片头不显得突兀
DEFAULT_AUDIO_FADE_IN = 0.6


async def build_intro(
    cover_path: str,
    first_clip_path: str,
    out_path: Path,
    w: int,
    h: int,
    duration: float = 2.0,
    fade_out_dur: float = 0.4,
    audio_fade_in_dur: float = DEFAULT_AUDIO_FADE_IN,
    *,
    label: str = "intro",
) -> Optional[str]:
    """生成封面片头视频。

    参数:
      cover_path:       封面图路径（jpg）
      first_clip_path:  第一个正片片段路径，取其音频做片头背景音
      out_path:         输出 intro.mp4 路径
      w, h:             目标分辨率（与正片一致）
      duration:         片头总时长（秒）
      fade_out_dur:     片头结尾视频淡出时长（秒）
      audio_fade_in_dur:首段音频淡入时长（秒）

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

    # ---- 第一次尝试：用第一个片段的音频 ----
    # 输入：[0] 封面图（loop） [1] 第一个片段（取音频）
    # afade 开头淡入，-t 限定片头时长
    afade = f"afade=t=in:st=0:d={audio_fade_in_dur:.3f}"
    args = [
        "-loop", "1", "-i", str(cover_path),
        "-i", str(first_clip_path),
        "-filter_complex",
        f"[0:v]{vf}[v];[1:a]atrim=duration={duration:.3f},{afade}[a]",
        "-map", "[v]", "-map", "[a]",
        "-t", f"{duration:.3f}",
        *video_encode_args(),
        *audio_encode_args(),
        "-movflags", "+faststart",
        str(out_path),
    ]
    res = await run_ffmpeg(args, total_duration=duration, label=label)
    if res.success and out_path.exists():
        logger.info("[%s] 片头生成成功: %s", label, out_path)
        return str(out_path)

    logger.warning(
        "[%s] 取首段音频失败，回退静音轨: %s", label, res.error_message()
    )

    # ---- 回退：源无音频，用静音轨 ----
    args2 = [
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
    res2 = await run_ffmpeg(args2, total_duration=duration, label=f"{label}_silent")
    if res2.success and out_path.exists():
        logger.info("[%s] 片头生成成功（静音轨）: %s", label, out_path)
        return str(out_path)

    logger.error("[%s] 片头生成失败: %s", label, res2.error_message())
    return None
