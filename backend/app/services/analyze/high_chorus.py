"""高潮检测：定位歌曲副歌片段。

不依赖 librosa（避免重依赖），用 numpy + ffmpeg 解码 PCM 实现。

算法：
1. ffmpeg 把音频解码成单声道 PCM（16kHz）
2. 分帧计算 RMS 能量
3. 能量峰值区域 + 副歌结构启发式（通常在 30%~80% 时长段）定位
4. 返回 [start, end] 区间，默认 ~20s

策略：
- 找能量最高的 ~20s 窗口（滑动窗口求和取最大）
- 偏好落在 30%~70% 时长段（副歌常见位置）
- 回退：若太短，取 30%~60% 区间
"""
from __future__ import annotations

import asyncio
from typing import Optional

from app.core.config import settings
from app.core.logging import get_logger
from app.tasks.ffmpeg import probe_duration

logger = get_logger(__name__)

# 采样率（16kHz 单声道足够做能量分析）
SAMPLE_RATE = 16000
# 默认目标片段长度（秒）
DEFAULT_TARGET = 20.0
# 最小片段长度
MIN_TARGET = 8.0


async def decode_pcm_mono(audio_path: str, sr: int = SAMPLE_RATE) -> tuple["list", int]:
    """用 ffmpeg 把音频解码成单声道 float32 PCM。

    返回 (samples numpy array, sample_rate)。
    """
    import numpy as np

    proc = await asyncio.create_subprocess_exec(
        settings.FFMPEG_BIN,
        "-i", audio_path,
        "-vn",                    # 不要视频
        "-ac", "1",               # 单声道
        "-ar", str(sr),           # 重采样
        "-f", "f32le",            # 32位浮点 little-endian
        "-",                      # 输出到 stdout
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await proc.communicate()
    if proc.returncode != 0 or not stdout:
        raise RuntimeError("ffmpeg 解码音频失败")

    samples = np.frombuffer(stdout, dtype=np.float32)
    return samples, sr


def _rms_energy(samples, sr: int, frame_ms: int = 50) -> "list":
    """分帧计算 RMS 能量。

    frame_ms: 每帧毫秒数（50ms → 每帧 800 samples @16kHz）
    """
    import numpy as np

    frame_len = int(sr * frame_ms / 1000)
    n_frames = len(samples) // frame_len
    if n_frames == 0:
        return np.array([float(np.sqrt(np.mean(samples ** 2)))])

    # 截断到整帧
    trimmed = samples[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(trimmed ** 2, axis=1))
    return rms


def find_chorus(
    samples, sr: int, duration: float,
    target_len: float = DEFAULT_TARGET,
) -> tuple[float, float]:
    """定位副歌区间 [start, end]（秒）。

    算法：
    1. 算 RMS 能量曲线
    2. 用 target_len 长度的滑动窗口求能量和
    3. 在「偏好区域」(25%~75% 时长) 内找能量峰值窗口
    4. 回退策略保证总有合理结果
    """
    import numpy as np

    if duration < target_len + 2:
        # 歌曲太短，直接取整首或前 target_len 秒
        end = min(duration, target_len)
        return 0.0, max(MIN_TARGET, end)

    rms = _rms_energy(samples, sr, frame_ms=50)
    frame_ms = 50
    frames_per_sec = 1000 / frame_ms  # 20 帧/秒

    # 滑动窗口大小（帧数）
    win_frames = max(1, int(target_len * frames_per_sec))

    # 滑动窗口求和（能量积分）
    if len(rms) >= win_frames:
        # 用 cumsum 加速
        cumsum = np.cumsum(rms)
        win_sum = cumsum[win_frames - 1:] - np.concatenate([[0], cumsum[:-win_frames]])
    else:
        win_sum = np.array([rms.sum()])
        win_frames = len(rms)

    # 偏好区域：25%~75% 时长（副歌通常在中后段）
    total_frames = len(win_sum)
    pref_lo = int(total_frames * 0.25)
    pref_hi = int(total_frames * 0.75)

    # 在偏好区域内找最大值
    if pref_hi > pref_lo:
        region = win_sum[pref_lo:pref_hi]
        peak_in_region = pref_lo + int(np.argmax(region))
    else:
        peak_in_region = int(np.argmax(win_sum))

    # 转回时间（秒）
    start_sec = peak_in_region / frames_per_sec
    end_sec = start_sec + target_len

    # 边界保护
    start_sec = max(0.0, start_sec)
    if end_sec > duration:
        end_sec = duration
        start_sec = max(0.0, end_sec - target_len)

    # 确保不小于最小长度
    if end_sec - start_sec < MIN_TARGET:
        start_sec = max(0.0, duration * 0.3)
        end_sec = min(duration, start_sec + target_len)

    logger.debug("高潮检测: dur=%.1fs -> [%.1f, %.1f] (能量峰值法)", duration, start_sec, end_sec)
    return float(start_sec), float(end_sec)


async def detect_chorus(
    audio_path: str,
    target_len: float = DEFAULT_TARGET,
) -> tuple[float, float]:
    """完整的高潮检测：解码 → 分析 → 返回区间。

    失败时回退到 [30%, 30%+target_len]。
    """
    duration = await probe_duration(audio_path)
    if not duration or duration <= 0:
        return 0.0, DEFAULT_TARGET

    try:
        samples, sr = await decode_pcm_mono(audio_path)
        return find_chorus(samples, sr, duration, target_len)
    except Exception as e:
        logger.warning("高潮检测失败，回退默认区间: %s", e)
        start = duration * 0.3
        end = min(duration, start + target_len)
        return start, end
