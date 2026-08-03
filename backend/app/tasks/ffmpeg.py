"""FFmpeg 子进程封装。

统一处理：进程创建、stderr 解析进度、错误捕获。
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Optional

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# 解析 ffmpeg 输出中的总时长 / 当前进度
_RE_TIME = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")
_RE_DURATION = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


@dataclass
class FFmpegResult:
    returncode: int
    stderr: str
    success: bool

    def error_message(self) -> Optional[str]:
        if self.success:
            return None
        # 取 stderr 最后几行作为错误
        tail = self.stderr.strip().splitlines()[-5:]
        return "\n".join(tail) or "ffmpeg 执行失败"


def _parse_time(h: str, m: str, s: str) -> float:
    return int(h) * 3600 + int(m) * 60 + float(s)


async def _probe_duration(path: str) -> Optional[float]:
    """用 ffprobe 取媒体时长（秒）。失败返回 None。"""
    try:
        proc = await asyncio.create_subprocess_exec(
            settings.FFPROBE_BIN,
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        if proc.returncode == 0:
            return float(stdout.decode().strip())
    except Exception as e:
        logger.warning("ffprobe 失败: %s", e)
    return None


async def run_ffmpeg(
    args: list[str],
    *,
    total_duration: Optional[float] = None,
    on_progress: Optional[callable] = None,
    label: str = "ffmpeg",
) -> FFmpegResult:
    """运行 ffmpeg 并实时解析进度。

    args: ffmpeg 命令行参数（不含 ffmpeg 本身）。
    total_duration: 用于计算进度百分比；为 None 时尝试从 stderr 解析。
    on_progress: 回调(progress: 0~1)。
    """
    cmd = [settings.FFMPEG_BIN, "-y", "-hide_banner", *args]
    logger.info("[%s] exec: %s", label, " ".join(cmd))

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    stderr_lines: list[str] = []
    detected_duration = total_duration
    last_progress = 0.0

    assert proc.stderr is not None
    while True:
        line = await proc.stderr.readline()
        if not line:
            break
        text = line.decode(errors="ignore").rstrip()
        stderr_lines.append(text)

        # 解析总时长
        if detected_duration is None:
            m = _RE_DURATION.search(text)
            if m:
                detected_duration = _parse_time(*m.groups())

        # 解析当前进度
        m = _RE_TIME.search(text)
        if m and detected_duration and detected_duration > 0:
            cur = _parse_time(*m.groups())
            prog = max(0.0, min(0.99, cur / detected_duration))
            if prog - last_progress > 0.01:
                last_progress = prog
                if on_progress:
                    try:
                        on_progress(prog)
                    except Exception:
                        logger.exception("on_progress 回调异常")

    await proc.wait()
    stderr = "\n".join(stderr_lines)
    success = proc.returncode == 0

    if on_progress and success:
        on_progress(1.0)

    if not success:
        logger.error("[%s] 失败 rc=%s\n%s", label, proc.returncode, stderr[-500:])

    return FFmpegResult(returncode=proc.returncode or -1, stderr=stderr, success=success)


async def probe_duration(path: str) -> Optional[float]:
    return await _probe_duration(path)
