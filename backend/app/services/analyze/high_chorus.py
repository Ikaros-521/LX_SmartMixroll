"""高潮检测：定位歌曲副歌片段。

两种模式（CHORUS_DETECT_MODE 配置切换）：
- energy: numpy + ffmpeg 能量峰值法（默认，无外部依赖）
- llm:    LLM 根据歌词语义 + 歌曲信息定位副歌（更懂音乐结构）

统一入口 detect_chorus() 按 config 分发。
"""
from __future__ import annotations

import asyncio
import json
from typing import Optional

from app.core.config import settings
from app.core.logging import get_logger
from app.tasks.ffmpeg import probe_duration

logger = get_logger(__name__)

SAMPLE_RATE = 16000
DEFAULT_TARGET = 20.0
MIN_TARGET = 8.0


# ============================================================
# 公共入口
# ============================================================
async def detect_chorus(
    audio_path: str,
    target_len: float = DEFAULT_TARGET,
    *,
    mode: Optional[str] = None,
    title: str = "",
    artist: str = "",
    lrc_path: Optional[str] = None,
    duration: Optional[float] = None,
) -> tuple[float, float]:
    """检测高潮区间 [start, end]（秒）。

    mode: energy / llm；为 None 时读 config.CHORUS_DETECT_MODE
    """
    if duration is None:
        duration = await probe_duration(audio_path)
    if not duration or duration <= 0:
        return 0.0, DEFAULT_TARGET

    use_mode = mode or settings.CHORUS_DETECT_MODE
    target_len = min(target_len, settings.CHORUS_TARGET_LEN or target_len)

    try:
        if use_mode == "llm":
            return await _detect_by_llm(
                title, artist, lrc_path, duration, target_len, audio_path
            )
        return await _detect_by_energy(audio_path, duration, target_len)
    except Exception as e:
        logger.warning("高潮检测(%s)失败，回退默认区间: %s", use_mode, e)
        start = duration * 0.3
        end = min(duration, start + target_len)
        return start, end


# ============================================================
# energy 法（numpy + ffmpeg）
# ============================================================
async def _detect_by_energy(
    audio_path: str, duration: float, target_len: float
) -> tuple[float, float]:
    samples, sr = await decode_pcm_mono(audio_path)
    return find_chorus(samples, sr, duration, target_len)


async def decode_pcm_mono(audio_path: str, sr: int = SAMPLE_RATE):
    """用 ffmpeg 把音频解码成单声道 float32 PCM。"""
    import numpy as np

    proc = await asyncio.create_subprocess_exec(
        settings.FFMPEG_BIN,
        "-i", audio_path, "-vn", "-ac", "1", "-ar", str(sr),
        "-f", "f32le", "-",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await proc.communicate()
    if proc.returncode != 0 or not stdout:
        raise RuntimeError("ffmpeg 解码音频失败")
    samples = np.frombuffer(stdout, dtype=np.float32)
    return samples, sr


def _rms_energy(samples, sr: int, frame_ms: int = 50):
    import numpy as np
    frame_len = int(sr * frame_ms / 1000)
    n_frames = len(samples) // frame_len
    if n_frames == 0:
        return np.array([float(np.sqrt(np.mean(samples ** 2)))])
    trimmed = samples[: n_frames * frame_len].reshape(n_frames, frame_len)
    return np.sqrt(np.mean(trimmed ** 2, axis=1))


def find_chorus(samples, sr: int, duration: float, target_len: float = DEFAULT_TARGET):
    """能量峰值法定位副歌。"""
    import numpy as np

    if duration < target_len + 2:
        return 0.0, max(MIN_TARGET, min(duration, target_len))

    rms = _rms_energy(samples, sr, frame_ms=50)
    frames_per_sec = 1000 / 50
    win_frames = max(1, int(target_len * frames_per_sec))

    if len(rms) >= win_frames:
        cumsum = np.cumsum(rms)
        win_sum = cumsum[win_frames - 1:] - np.concatenate([[0], cumsum[:-win_frames]])
    else:
        win_sum = np.array([rms.sum()])

    total_frames = len(win_sum)
    pref_lo = int(total_frames * 0.25)
    pref_hi = int(total_frames * 0.75)

    if pref_hi > pref_lo:
        region = win_sum[pref_lo:pref_hi]
        peak = pref_lo + int(np.argmax(region))
    else:
        peak = int(np.argmax(win_sum))

    start_sec = max(0.0, peak / frames_per_sec)
    end_sec = min(duration, start_sec + target_len)
    if end_sec - start_sec < MIN_TARGET:
        start_sec = max(0.0, duration * 0.3)
        end_sec = min(duration, start_sec + target_len)
    logger.debug("energy 高潮: [%.1f, %.1f]", start_sec, end_sec)
    return float(start_sec), float(end_sec)


# ============================================================
# llm 法（OpenAI 兼容 API）
# ============================================================
async def _detect_by_llm(
    title: str,
    artist: str,
    lrc_path: Optional[str],
    duration: float,
    target_len: float,
    audio_path: str,
) -> tuple[float, float]:
    """LLM 法：把歌词+元信息喂给 LLM，让它判断副歌位置。

    需要配置 LLM_API_KEY。无歌词或无 key 时回退 energy 法。
    """
    if not settings.LLM_API_KEY:
        logger.info("LLM 法未配置 API Key，回退 energy 法")
        return await _detect_by_energy(audio_path, duration, target_len)

    # 读歌词
    lrc_text = ""
    if lrc_path:
        from app.services.render.lyrics import parse_lrc_file
        parsed = parse_lrc_file(lrc_path)
        # 给 LLM 带时间戳的歌词（让它能给出时间）
        lrc_text = "\n".join(
            f"[{ln.start:.1f}s] {ln.text}" for ln in parsed.lines
        )
    if not lrc_text:
        logger.info("LLM 法无歌词可用，回退 energy 法")
        return await _detect_by_energy(audio_path, duration, target_len)

    prompt = _build_llm_prompt(title, artist, duration, target_len, lrc_text)
    try:
        result = await _call_llm(prompt)
        start, end = _parse_llm_result(result, duration, target_len)
        logger.info("LLM 高潮: [%.1f, %.1f] (%.1fs)", start, end, end - start)
        return start, end
    except Exception as e:
        logger.warning("LLM 调用失败，回退 energy: %s", e)
        return await _detect_by_energy(audio_path, duration, target_len)


def _build_llm_prompt(
    title: str, artist: str, duration: float, target_len: float, lrc_text: str
) -> str:
    """构造让 LLM 定位副歌的 prompt。"""
    return f"""你是一位专业音乐制作人。请根据以下歌曲信息，找出最适合作为这首歌「高潮/副歌片段」的时间区间。

歌曲信息：
- 标题：{title}
- 歌手：{artist}
- 总时长：{duration:.1f} 秒
- 目标片段长度：约 {target_len:.0f} 秒

歌词（带时间戳，单位秒）：
{lrc_text}

请基于流行歌曲的常见结构（前奏→主歌→副歌→桥段→副歌→尾奏），
找出最具代表性、最有记忆点的高潮段落（通常是副歌部分）。

要求：
1. 返回 JSON，格式：{{"start": 起始秒数, "end": 结束秒数, "reason": 简短理由}}
2. 片段长度尽量接近 {target_len:.0f} 秒
3. start >= 0，end <= {duration:.1f}
4. 只返回 JSON，不要其它文字

开始："""


async def _call_llm(prompt: str) -> str:
    """调用 OpenAI 兼容的 chat completions 接口。"""
    import httpx

    headers = {
        "Authorization": f"Bearer {settings.LLM_API_KEY}",
        "Content-Type": "application/json",
    }
    body = {
        "model": settings.LLM_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
        "max_tokens": 200,
    }
    async with httpx.AsyncClient(timeout=30.0) as cli:
        r = await cli.post(
            f"{settings.LLM_BASE_URL}/chat/completions",
            headers=headers, json=body,
        )
        r.raise_for_status()
        data = r.json()
    content = data["choices"][0]["message"]["content"].strip()
    # 容错：去掉可能的 markdown 代码块标记
    if content.startswith("```"):
        content = content.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    return content


def _parse_llm_result(
    content: str, duration: float, target_len: float
) -> tuple[float, float]:
    """解析 LLM 返回的 JSON。"""
    try:
        obj = json.loads(content)
        start = float(obj.get("start", 0))
        end = float(obj.get("end", target_len))
        # 边界保护
        start = max(0.0, min(start, duration - MIN_TARGET))
        end = max(start + MIN_TARGET, min(end, duration))
        return start, end
    except Exception as e:
        raise ValueError(f"无法解析 LLM 结果: {content[:100]}") from e
