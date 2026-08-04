"""FFmpeg 子进程封装。

统一处理：进程创建、stderr 解析进度、错误捕获。

兼容性要点（Windows）:
  - asyncio.create_subprocess_exec 需要 ProactorEventLoop；
    若在 SelectorEventLoop 中调用会抛 NotImplementedError，
    此时自动降级到 subprocess.run + asyncio.to_thread（同步实现）。
  - 同步实现对中文/非 ASCII 路径更友好（CreateProcessW）。
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable, Optional

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# 解析 ffmpeg 输出中的总时长 / 当前进度
_RE_TIME = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")
_RE_DURATION = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def _ensure_proactor_policy() -> None:
    """Windows 下强制使用 ProactorEventLoop 策略（asyncio 子进程需要）。

    注意：必须在任何事件循环创建之前调用才生效；
    如果调用时已有 SelectorEventLoop 在跑，就只能走同步兜底分支，
    所以本函数是尽力而为，真正的保障在各 subprocess 调用处的 NotImplementedError 降级。
    """
    if sys.platform != "win32":
        return
    try:
        policy = asyncio.get_event_loop_policy()
        if not isinstance(policy, asyncio.WindowsProactorEventLoopPolicy):  # type: ignore[attr-defined]
            logger.warning(
                "当前 asyncio 策略为 %s，切换到 WindowsProactorEventLoopPolicy "
                "以支持异步子进程。若仍报 NotImplementedError，将自动走同步兜底。",
                type(policy).__name__,
            )
            asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        logger.debug("设置事件循环策略失败（忽略）: %s", e)


_ensure_proactor_policy()


@dataclass
class FFmpegResult:
    returncode: int
    stderr: str
    success: bool

    def error_message(self) -> Optional[str]:
        if self.success:
            return None
        tail = self.stderr.strip().splitlines()[-5:]
        return "\n".join(tail) or "ffmpeg 执行失败"


def _parse_time(h: str, m: str, s: str) -> float:
    return int(h) * 3600 + int(m) * 60 + float(s)


def _which_bin(name: str, configured: str) -> str:
    """返回可执行文件的绝对路径（若配置项里是相对路径/裸名则用 shutil.which 查找）。

    如果找不到则原样返回 configured（后续调用会抛 FileNotFoundError 让上层捕获）。
    """
    if os.path.isabs(configured) and os.path.exists(configured):
        return configured
    found = shutil.which(configured)
    if found:
        return found
    return configured


def _sync_run(cmd: list[str], capture_stderr_lines: bool = False,
              on_progress_line: Optional[Callable[[str], None]] = None
              ) -> tuple[int, str, str]:
    """同步执行子进程（Windows 中文路径安全的兜底实现）。

    - 编码强制用 utf-8 读取（errors=ignore 兜底）
    - 如提供 on_progress_line 则按行实时喂给回调，供进度解析
    """
    # Windows 下显式指定 UTF-8 控制台代码页，避免 cp936/gbk 解码乱码
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    creationflags = 0
    if sys.platform == "win32":
        # CREATE_NO_WINDOW = 0x0800_0000，防止弹出控制台黑框
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    stderr_lines: list[str] = []
    stdout_buf: list[str] = []

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if capture_stderr_lines or on_progress_line else subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            env=env,
            creationflags=creationflags,
        )
    except FileNotFoundError:
        raise
    except OSError as e:
        # 路径过长、权限不足等
        logger.warning("同步子进程启动失败 OSError: %s, cmd=%s", e, cmd[0])
        return -1, "", f"OSError: {e}"

    assert proc.stdout is not None and proc.stderr is not None

    # ffmpeg/ffprobe 把人类可读输出都写 stderr，stdout 只在 -show_entries 等时有内容
    import threading

    def _read_stdout() -> None:
        try:
            for raw in proc.stdout:
                try:
                    stdout_buf.append(raw.decode("utf-8"))
                except UnicodeDecodeError:
                    stdout_buf.append(raw.decode("utf-8", errors="ignore"))
        except Exception:  # noqa: BLE001
            pass

    def _read_stderr() -> None:
        try:
            for raw in proc.stderr:
                try:
                    text = raw.decode("utf-8").rstrip()
                except UnicodeDecodeError:
                    text = raw.decode("utf-8", errors="ignore").rstrip()
                stderr_lines.append(text)
                if on_progress_line:
                    try:
                        on_progress_line(text)
                    except Exception:  # noqa: BLE001
                        logger.exception("on_progress_line 回调异常")
        except Exception:  # noqa: BLE001
            pass

    t_out = threading.Thread(target=_read_stdout, daemon=True)
    t_err = threading.Thread(target=_read_stderr, daemon=True)
    t_out.start()
    t_err.start()

    rc = proc.wait()
    t_out.join(timeout=5)
    t_err.join(timeout=5)

    return rc, "".join(stdout_buf), "\n".join(stderr_lines)


async def _probe_duration(path: str) -> Optional[float]:
    """用 ffprobe 取媒体时长（秒）。失败返回 None。"""
    if not path:
        logger.warning("ffprobe 路径为空")
        return None
    if not os.path.exists(path):
        logger.warning("ffprobe 音频文件不存在: %s", path)
        return None

    ffprobe_bin = _which_bin("ffprobe", settings.FFPROBE_BIN)
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        path,
    ]

    # ---------- 优先: asyncio 异步子进程 ----------
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode == 0:
            out = stdout.decode().strip()
            if out:
                return float(out)
            logger.warning("ffprobe 输出为空 (returncode=0), path=%s", path)
        else:
            err_text = stderr.decode(errors="ignore").strip()
            logger.warning(
                "ffprobe 失败 rc=%s, path=%s, stderr=%s",
                proc.returncode, path, err_text or "<empty>",
            )
    except NotImplementedError:
        logger.info(
            "ffprobe 异步子进程不可用 (NotImplementedError)，切换同步兜底。"
            " 建议在程序入口设置 WindowsProactorEventLoopPolicy 以获得最佳性能。"
        )
        return await _probe_duration_sync_fallback(cmd, path)
    except FileNotFoundError as e:
        logger.warning(
            "ffprobe 可执行文件未找到: bin=%s (resolved=%s), err=%s. "
            "请确认 ffmpeg/ffprobe 已加入 PATH 或在 .env 中设置 FFPROBE_BIN 为完整路径",
            settings.FFPROBE_BIN, ffprobe_bin, e,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "ffprobe 异常 (%s): %s, path=%s", type(e).__name__, e, path,
        )

    # ---------- 兜底1: ffmpeg -i 异步 ----------
    logger.warning("ffprobe 兜底: 尝试用 ffmpeg -i 解析时长 path=%s", path)
    ffmpeg_bin = _which_bin("ffmpeg", settings.FFMPEG_BIN)
    ffmpeg_cmd = [ffmpeg_bin, "-i", path]
    try:
        proc = await asyncio.create_subprocess_exec(
            *ffmpeg_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        text = stderr.decode(errors="ignore")
        m = _RE_DURATION.search(text)
        if m:
            dur = _parse_time(*m.groups())
            logger.info("ffmpeg 兜底解析时长成功: %.2fs, path=%s", dur, path)
            return dur
        logger.warning("ffmpeg 兜底也未找到 Duration, path=%s, tail=%s",
                       path, text[-300:])
    except NotImplementedError:
        logger.info("ffmpeg -i 异步不可用，切换同步兜底 path=%s", path)
        return _probe_duration_sync_ffmpeg(path, ffmpeg_bin)
    except FileNotFoundError as e:
        logger.warning("ffmpeg 可执行文件未找到: bin=%s (resolved=%s), err=%s",
                       settings.FFMPEG_BIN, ffmpeg_bin, e)
    except Exception as e:  # noqa: BLE001
        logger.warning("ffmpeg 兜底异常 (%s): %s, path=%s",
                       type(e).__name__, e, path)

    return None


async def _probe_duration_sync_fallback(cmd: list[str], path: str) -> Optional[float]:
    """NotImplementedError 降级分支：同步跑 ffprobe。"""
    try:
        rc, stdout, stderr_text = await asyncio.to_thread(_sync_run, cmd)
        if rc == 0:
            out = stdout.strip()
            if out:
                dur = float(out)
                logger.info("同步 ffprobe 成功: %.2fs, path=%s", dur, path)
                return dur
        logger.warning("同步 ffprobe 失败 rc=%s, stderr=%s, path=%s",
                       rc, stderr_text[-300:], path)
    except Exception as e:  # noqa: BLE001
        logger.warning("同步 ffprobe 异常 (%s): %s, path=%s", type(e).__name__, e, path)

    # 同步 ffprobe 也失败 -> 再尝试同步 ffmpeg -i
    ffmpeg_bin = _which_bin("ffmpeg", settings.FFMPEG_BIN)
    return _probe_duration_sync_ffmpeg(path, ffmpeg_bin)


def _probe_duration_sync_ffmpeg(path: str, ffmpeg_bin: str) -> Optional[float]:
    """同步跑 ffmpeg -i 解析 Duration。"""
    cmd = [ffmpeg_bin, "-i", path]
    try:
        rc, _, stderr_text = _sync_run(cmd)
        m = _RE_DURATION.search(stderr_text)
        if m:
            dur = _parse_time(*m.groups())
            logger.info("同步 ffmpeg -i 解析时长成功: %.2fs, path=%s", dur, path)
            return dur
        logger.warning("同步 ffmpeg -i 未找到 Duration rc=%s, tail=%s, path=%s",
                       rc, stderr_text[-300:], path)
    except Exception as e:  # noqa: BLE001
        logger.warning("同步 ffmpeg -i 异常 (%s): %s, path=%s", type(e).__name__, e, path)
    return None


async def run_ffmpeg(
    args: list[str],
    *,
    total_duration: Optional[float] = None,
    on_progress: Optional[Callable[[float], None]] = None,
    label: str = "ffmpeg",
) -> FFmpegResult:
    """运行 ffmpeg 并实时解析进度。

    args: ffmpeg 命令行参数（不含 ffmpeg 本身）。
    total_duration: 用于计算进度百分比；为 None 时尝试从 stderr 解析。
    on_progress: 回调(progress: 0~1)。
    """
    ffmpeg_bin = _which_bin("ffmpeg", settings.FFMPEG_BIN)
    cmd = [ffmpeg_bin, "-y", "-hide_banner", *args]
    logger.info("[%s] exec: %s", label, " ".join(cmd))

    # ---------- 优先: asyncio 异步实现 ----------
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        return await _run_ffmpeg_async(proc, total_duration, on_progress, label)
    except NotImplementedError:
        logger.info(
            "[%s] 异步子进程不可用 (NotImplementedError)，切换同步 ffmpeg 实现", label,
        )
        return await _run_ffmpeg_sync(cmd, total_duration, on_progress, label)
    except FileNotFoundError as e:
        msg = (
            f"ffmpeg 可执行文件未找到: bin={settings.FFMPEG_BIN} "
            f"(resolved={ffmpeg_bin}), err={e}. 请加入 PATH 或设置 .env 中 FFMPEG_BIN"
        )
        logger.error("[%s] %s", label, msg)
        return FFmpegResult(returncode=-1, stderr=msg, success=False)


async def _run_ffmpeg_async(
    proc, total_duration: Optional[float],
    on_progress: Optional[Callable[[float], None]], label: str,
) -> FFmpegResult:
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

        if detected_duration is None:
            m = _RE_DURATION.search(text)
            if m:
                detected_duration = _parse_time(*m.groups())

        m = _RE_TIME.search(text)
        if m and detected_duration and detected_duration > 0:
            cur = _parse_time(*m.groups())
            prog = max(0.0, min(0.99, cur / detected_duration))
            if prog - last_progress > 0.01:
                last_progress = prog
                if on_progress:
                    try:
                        on_progress(prog)
                    except Exception:  # noqa: BLE001
                        logger.exception("on_progress 回调异常")

    await proc.wait()
    stderr = "\n".join(stderr_lines)
    success = proc.returncode == 0

    if on_progress and success:
        on_progress(1.0)

    if not success:
        logger.error("[%s] 失败 rc=%s\n%s", label, proc.returncode, stderr[-500:])

    return FFmpegResult(returncode=proc.returncode or -1, stderr=stderr, success=success)


async def _run_ffmpeg_sync(
    cmd: list[str], total_duration: Optional[float],
    on_progress: Optional[Callable[[float], None]], label: str,
) -> FFmpegResult:
    """同步 ffmpeg：在 to_thread 中跑 Popen，通过 line 回调跨线程进度上报。"""
    state = {
        "detected": total_duration,
        "last": 0.0,
    }

    def on_line(text: str) -> None:
        if state["detected"] is None:
            m = _RE_DURATION.search(text)
            if m:
                state["detected"] = _parse_time(*m.groups())
        m = _RE_TIME.search(text)
        if m and state["detected"] and state["detected"] > 0 and on_progress:
            cur = _parse_time(*m.groups())
            prog = max(0.0, min(0.99, cur / state["detected"]))
            if prog - state["last"] > 0.01:
                state["last"] = prog
                try:
                    # 注意：on_progress 是同步回调，内部可能调用 asyncio.create_task
                    # 在非事件循环线程里 create_task 会失败，这里吞掉异常；
                    # 进度更新不是致命错误，丢几帧进度没关系。
                    on_progress(prog)
                except Exception:  # noqa: BLE001
                    pass

    rc, _, stderr_text = await asyncio.to_thread(
        _sync_run, cmd, True, on_line,
    )

    success = rc == 0
    if on_progress and success:
        try:
            on_progress(1.0)
        except Exception:  # noqa: BLE001
            pass

    if not success:
        logger.error("[%s] 同步失败 rc=%s\n%s", label, rc, stderr_text[-500:])

    return FFmpegResult(returncode=rc or -1, stderr=stderr_text, success=success)


async def probe_duration(path: str) -> Optional[float]:
    return await _probe_duration(path)
