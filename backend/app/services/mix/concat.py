"""视频拼接引擎。

两种模式：
1. concat demuxer（无转场 / simple fade）：最快，所有片段规格一致时直接拼。
2. xfade（交叉淡化）：用 filter_complex 把多个视频交叉淡化拼接，
   每个 xfade 在前一段末尾 transition_dur 秒处开始下一段。

xfade 的 filter_complex 构造比较复杂，关键点：
  [0:v][1:v]xfade=transition=fade:duration=D:offset=(dur0-D)[v01];
  [v01][2:v]xfade=...:offset=(dur0+dur1-2D)[v012]; ...
  音频同步用 acrossfade。
"""
from __future__ import annotations

import asyncio
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.core.config import media_subdir, settings
from app.core.logging import get_logger
from app.services.mix.mixer import T_NONE, T_FADE, T_XFADE, SelectedClip
from app.tasks.ffmpeg import probe_duration, run_ffmpeg

logger = get_logger(__name__)


@dataclass
class ConcatResult:
    success: bool
    output_path: str
    duration: float
    clip_count: int
    error: Optional[str] = None


async def concat_clips(
    selected: list[SelectedClip],
    out_path: Path,
    transition: str,
    transition_dur: float,
    *,
    on_progress=None,
) -> ConcatResult:
    """拼接多个片段。

    transition: none / fade / xfade
    transition_dur: 转场时长（秒），xfade/fade 用
    on_progress: 进度回调 (0~1)
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if not selected:
        return ConcatResult(False, "", 0, 0, error="没有可拼接的片段")

    # 校验所有片段存在 + 规格（分辨率/比例）一致
    paths: list[str] = []
    for s in selected:
        p = s.clip.path
        if not p or not Path(p).exists():
            return ConcatResult(False, "", 0, 0, error=f"片段文件缺失: {s.clip.id}")
        paths.append(p)

    # 统一规格：取第一个片段的分辨率作目标（避免 xfade 因规格不同失败）
    target_w, target_h = await _probe_dims(paths[0])

    n = len(selected)
    logger.info("拼接 %d 个片段, 转场=%s dur=%.2fs, 目标 %dx%d",
                n, transition, transition_dur, target_w, target_h)

    # 选拼接策略
    use_xfade = (
        transition == T_XFADE
        and n >= 2
        and transition_dur > 0
    )

    if use_xfade:
        return await _concat_xfade(
            selected, out_path, paths, transition_dur,
            target_w, target_h, on_progress,
        )
    else:
        return await _concat_simple(
            selected, out_path, paths,
            target_w, target_h, transition == T_FADE, transition_dur,
            on_progress,
        )


async def _concat_simple(
    selected, out_path, paths, w, h,
    do_fade: bool, fade_dur: float, on_progress,
) -> ConcatResult:
    """concat demuxer 拼接。可选给每段加 fade in/out。"""
    work = media_subdir("outputs") / "_work"
    work.mkdir(parents=True, exist_ok=True)

    # 若需要 fade 或规格不完全一致，先把每段规格化
    norm_paths: list[str] = []
    need_normalize = do_fade or True  # 规格化保证 concat demuxer 一定成功

    if need_normalize:
        total = len(paths)
        for i, p in enumerate(paths):
            await _progress(on_progress, i / total * 0.4, f"规格化片段 {i+1}/{total}")
            norm = await _normalize_clip(p, work / f"norm_{i:04d}.mp4", w, h, do_fade, fade_dur)
            norm_paths.append(str(norm))
    else:
        norm_paths = paths

    # concat demuxer 文件
    list_file = work / f"concatlist_{out_path.stem}.txt"
    list_file.write_text(
        "\n".join(f"file '{p}'" for p in norm_paths) + "\n",
        encoding="utf-8",
    )

    await _progress(on_progress, 0.45, "拼接中")
    args = [
        "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-c:v", "libx264", "-preset", settings.DEFAULT_PRESET,
        "-b:v", settings.DEFAULT_VIDEO_BITRATE,
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        str(out_path),
    ]
    res = await run_ffmpeg(args, on_progress=lambda p: _progress(
        on_progress, 0.45 + p * 0.5, "拼接中"
    ), label="concat_simple")
    if not res.success:
        return ConcatResult(False, "", 0, len(paths), error=res.error_message())

    dur = await probe_duration(str(out_path)) or 0.0
    await _progress(on_progress, 1.0, "完成")
    return ConcatResult(True, str(out_path), dur, len(paths))


async def _concat_xfade(
    selected, out_path, paths, transition_dur, w, h, on_progress,
) -> ConcatResult:
    """xfade 交叉淡化拼接。

    策略：先把每段规格化（统一分辨率/fps/带音频），再构建 filter_complex。
    对于较多片段，filter_complex 链会很长但 ffmpeg 能处理。
    """
    work = media_subdir("outputs") / "_work"
    work.mkdir(parents=True, exist_ok=True)

    # 1. 规格化每段（确保有音频轨、统一参数）
    total = len(paths)
    norm_paths: list[str] = []
    durations: list[float] = []
    for i, p in enumerate(paths):
        await _progress(on_progress, i / total * 0.4, f"规格化片段 {i+1}/{total}")
        d = await probe_duration(p) or 0
        durations.append(d)
        norm = await _normalize_clip(p, work / f"norm_{i:04d}.mp4", w, h, False, 0, ensure_audio=True)
        norm_paths.append(str(norm))

    # 2. 重新探测规格化后的时长（更准确）
    durations = [await probe_duration(p) or 0 for p in norm_paths]

    # 3. 构建 filter_complex
    # 输入：-i norm_0 -i norm_1 ...
    inputs: list[str] = []
    for p in norm_paths:
        inputs += ["-i", p]

    # 视频 xfade 链
    vfilter_parts: list[str] = []
    afilter_parts: list[str] = []
    # 累计 offset：每加一段，offset = 之前累计时长 - 该次转场时长
    cumulative = 0.0
    prev_v = "[0:v]"
    prev_a = "[0:a]"
    for i in range(1, total):
        offset = cumulative + durations[i - 1] - transition_dur
        if offset < 0:
            offset = 0
        out_v = f"[v{i}]"
        out_a = f"[a{i}]"
        vfilter_parts.append(
            f"{prev_v}[{i}:v]xfade=transition=fade:duration={transition_dur:.3f}:offset={offset:.3f}{out_v}"
        )
        afilter_parts.append(
            f"{prev_a}[{i}:a]acrossfade=d={transition_dur:.3f}{out_a}"
        )
        prev_v = out_v
        prev_a = out_a
        cumulative = offset

    filter_complex = ";".join(vfilter_parts + afilter_parts)
    # 末尾的视频流名
    final_v = prev_v
    final_a = prev_a

    await _progress(on_progress, 0.45, "xfade 拼接中")
    args = [
        *inputs,
        "-filter_complex", filter_complex,
        "-map", final_v, "-map", final_a,
        "-c:v", "libx264", "-preset", settings.DEFAULT_PRESET,
        "-b:v", settings.DEFAULT_VIDEO_BITRATE,
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        str(out_path),
    ]
    est_dur = sum(durations) - (total - 1) * transition_dur
    res = await run_ffmpeg(
        args, total_duration=max(1.0, est_dur),
        on_progress=lambda p: _progress(on_progress, 0.45 + p * 0.5, "xfade 拼接中"),
        label="concat_xfade",
    )
    if not res.success:
        # xfade 失败时回退 simple
        logger.warning("xfade 失败，回退 simple concat: %s", res.error_message())
        return await _concat_simple(
            selected, out_path, norm_paths, w, h, False, 0, on_progress,
        )

    dur = await probe_duration(str(out_path)) or 0.0
    await _progress(on_progress, 1.0, "完成")
    return ConcatResult(True, str(out_path), dur, total)


async def _normalize_clip(
    src: str, out: Path, w: int, h: int,
    do_fade: bool, fade_dur: float,
    ensure_audio: bool = True,
) -> Path:
    """规格化单个片段：统一分辨率/fps/pix_fmt，可选 fade，确保有音频轨。"""
    vf = (
        f"scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},fps={settings.DEFAULT_FPS},format=yuv420p"
    )
    if do_fade and fade_dur > 0:
        vf += f",fade=t=in:st=0:d={fade_dur:.2f},fade=t=out:st='duration-fade_dur':d={fade_dur:.2f}"

    args = [
        "-i", src,
        "-vf", vf,
        "-c:v", "libx264", "-preset", settings.DEFAULT_PRESET,
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
    ]
    if ensure_audio:
        # 若源无音频，用 anullsrc 补一条静音轨，避免 concat/xfade 失败
        # 通过判断：先用 -map 0，加 -f lavfi anullsrc 作备选较复杂；
        # 简单做法：直接加 -shortest 并依赖源音频。若源确实无音频，单独处理。
        args += ["-map", "0:a?", "-map", "0:v"]
    args += ["-movflags", "+faststart", str(out)]

    res = await run_ffmpeg(args, label="normalize")
    if not res.success:
        # 兜底：若因无音频失败，补静音轨
        logger.debug("规格化失败（可能无音频），尝试补静音轨: %s", src)
        args2 = [
            "-i", src,
            "-f", "lavfi", "-t", "0.1", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-vf", vf,
            "-c:v", "libx264", "-preset", settings.DEFAULT_PRESET,
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            "-map", "0:v", "-map", "1:a",
            "-shortest",
            "-movflags", "+faststart", str(out),
        ]
        res2 = await run_ffmpeg(args2, label="normalize_silent")
        if not res2.success:
            raise RuntimeError(f"片段规格化失败: {res2.error_message()}")
    return out


async def _probe_dims(path: str) -> tuple[int, int]:
    """探测视频分辨率。"""
    from app.tasks.ffmpeg import _probe_duration  # noqa
    import asyncio
    try:
        proc = await asyncio.create_subprocess_exec(
            settings.FFPROBE_BIN,
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-of", "csv=s=x:p=0",
            path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, _ = await proc.communicate()
        if proc.returncode == 0:
            text = out.decode().strip()
            w, h = text.split("x")
            return int(w), int(h)
    except Exception:
        pass
    return 1920, 1080


async def _progress(on_progress, p: float, msg: str = "") -> None:
    if on_progress:
        import asyncio
        asyncio.create_task(_emit(on_progress, p, msg))


async def _emit(cb, p, msg) -> None:
    try:
        cb(p, msg)
    except Exception:
        pass
