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
            if out and out.upper() != "N/A":
                try:
                    return float(out)
                except ValueError:
                    logger.warning("ffprobe 时长解析失败 out=%r, path=%s", out, path)
            else:
                logger.warning("ffprobe 输出为空或 N/A (returncode=0), path=%s", path)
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
            if out and out.upper() != "N/A":
                try:
                    dur = float(out)
                    logger.info("同步 ffprobe 成功: %.2fs, path=%s", dur, path)
                    return dur
                except ValueError:
                    logger.warning("同步 ffprobe 时长解析失败 out=%r, path=%s", out, path)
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

    def _handle_line(text: str) -> None:
        nonlocal detected_duration, last_progress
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

    assert proc.stderr is not None

    # 不能用 readline()：ffmpeg 的进度统计行以 \r 分隔（无 \n），asyncio
    # StreamReader 默认 64KB 缓冲上限会在长任务（约 5 分钟）时抛
    # LimitOverrunError/ValueError。改为按块读取（不受流上限约束）后
    # 手动按 \r / \n 分行。
    buf = b""
    try:
        while True:
            chunk = await proc.stderr.read(8192)
            if not chunk:
                break
            buf += chunk
            *lines, buf = re.split(rb"[\r\n]+", buf)
            for ln in lines:
                if ln.strip():
                    _handle_line(ln.decode(errors="ignore"))
        if buf.strip():
            _handle_line(buf.decode(errors="ignore"))
    except Exception:
        # 读取异常时终止 ffmpeg，避免遗留进程占用 GPU / 输出文件
        logger.exception("[%s] 读取 ffmpeg stderr 异常，终止进程", label)
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()
        raise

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


# --------------------------------------------------------------------------- #
# 媒体信息探测（分辨率 + 时长 + 类型）
# --------------------------------------------------------------------------- #


@dataclass
class MediaInfo:
    """探测到的媒体信息。任一字段探测失败为 None。"""
    width: Optional[int] = None
    height: Optional[int] = None
    duration: Optional[float] = None
    # media_type: "video" / "image" / None（无法判定）
    media_type: Optional[str] = None


def _run_ffprobe_sync(cmd: list[str]) -> tuple[int, str, str]:
    """同步执行 ffprobe（Windows 中文路径兜底）。"""
    return _sync_run(cmd)


async def probe_media_info(path: str) -> MediaInfo:
    """一次性探测媒体的分辨率 / 时长 / 类型。

    复用 _probe_duration 的三层降级思路（asyncio ffprobe → ffmpeg -i → 同步兜底），
    尽量一次 ffprobe 调用拿到全部信息，失败再逐项回退。

    对视频和图片都适用（图片无 duration，但能拿到 width/height）。
    """
    info = MediaInfo()
    if not path or not os.path.exists(path):
        logger.warning("probe_media_info 路径无效或不存在: %s", path)
        return info

    # 时长优先复用成熟的 _probe_duration
    info.duration = await _probe_duration(path)

    # ---------- 一次 ffprobe 同时拿 codec + 宽高（不用 -count_frames，对 pipe 格式更稳） ----------
    ffprobe_bin = _which_bin("ffprobe", settings.FFPROBE_BIN)
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,width,height",
        "-of", "csv=p=0",
        path,
    ]

    width_height: Optional[tuple[int, int]] = None
    codec_name: Optional[str] = None

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        if proc.returncode == 0:
            codec_name, width_height = _parse_probe_stream(stdout.decode())
    except NotImplementedError:
        logger.info("probe_media_info 异步子进程不可用，切换同步兜底。")
        try:
            rc, out, _ = await asyncio.to_thread(_run_ffprobe_sync, cmd)
            if rc == 0:
                codec_name, width_height = _parse_probe_stream(out)
        except FileNotFoundError as e:
            logger.warning("ffprobe 未找到: %s", e)
        except Exception as e:  # noqa: BLE001
            logger.warning("同步 ffprobe 异常 (%s): %s", type(e).__name__, e)
    except FileNotFoundError as e:
        logger.warning(
            "ffprobe 可执行文件未找到: bin=%s (resolved=%s), err=%s",
            settings.FFPROBE_BIN, ffprobe_bin, e,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("probe_media_info ffprobe 异常 (%s): %s", type(e).__name__, e)

    # ---------- 兜底：ffmpeg -i 从 stderr 解析分辨率 ----------
    if width_height is None:
        width_height, codec_name = await _wh_from_ffmpeg_dump(path)

    # ---------- 判定 media_type（优先用 codec，其次后缀） ----------
    is_image = _codec_is_image(codec_name)
    if is_image is None:
        ext = os.path.splitext(path)[1].lower()
        if ext in {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".tiff"}:
            is_image = True
        elif ext in {".mp4", ".mkv", ".mov", ".webm", ".avi", ".flv", ".ts", ".m4v"}:
            is_image = False

    if width_height is not None:
        info.width, info.height = width_height
    info.media_type = "image" if is_image else ("video" if is_image is False else None)

    return info


# 已知图片编解码（ffprobe codec_name）
_IMAGE_CODECS = {
    "png", "mjpeg", "jpeg", "bmp", "webp", "gif", "tiff",
}


def _codec_is_image(codec: Optional[str]) -> Optional[bool]:
    """根据 codec_name 判断是否图片。无法判断返回 None。"""
    if not codec:
        return None
    return codec.lower() in _IMAGE_CODECS


def _parse_probe_stream(text: str) -> tuple[Optional[str], Optional[tuple[int, int]]]:
    """解析 ffprobe csv 输出。

    形如 'h264,640,360' 或 'png,1920,1080'（codec,width,height）。
    返回 (codec_name, (width, height))。
    """
    text = text.strip()
    if not text:
        return None, None
    first = text.splitlines()[0].strip()
    parts = [p.strip() for p in first.split(",")]
    codec = parts[0] if parts and parts[0] else None
    # 去掉 codec 后，剩下应该是两个数字 width,height
    nums = [p for p in parts[1:] if p.isdigit()]
    wh: Optional[tuple[int, int]] = None
    if len(nums) >= 2:
        try:
            wh = (int(nums[0]), int(nums[1]))
        except ValueError:
            wh = None
    return codec, wh


async def _wh_from_ffmpeg_dump(path: str) -> tuple[Optional[tuple[int, int]], Optional[str]]:
    """用 ffmpeg -i 从 stderr 解析分辨率和 codec（兜底）。

    返回 ((width, height), codec_name)。
    """
    ffmpeg_bin = _which_bin("ffmpeg", settings.FFMPEG_BIN)
    cmd = [ffmpeg_bin, "-i", path]
    # ffmpeg -i 不带输出会以非 0 退出，但 stderr 信息齐全
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        text = stderr.decode(errors="ignore")
        return _extract_wh_from_dump(text)
    except NotImplementedError:
        try:
            _, _, stderr_text = await asyncio.to_thread(_sync_run, cmd)
            return _extract_wh_from_dump(stderr_text)
        except Exception as e:  # noqa: BLE001
            logger.warning("同步 ffmpeg -i 解析分辨率异常 (%s): %s", type(e).__name__, e)
    except FileNotFoundError as e:
        logger.warning("ffmpeg 未找到: %s", e)
    except Exception as e:  # noqa: BLE001
        logger.warning("_wh_from_ffmpeg_dump 异常 (%s): %s", type(e).__name__, e)
    return None, None


# 匹配 ffmpeg stderr 中 "Stream ... Video: h264, ..., 1920x1080 [..]"
_RE_DUMP = re.compile(r"Video:\s*([\w/]+)[^,]*,.*?(\d{2,5})x(\d{2,5})[,\s]")


def _extract_wh_from_dump(text: str) -> tuple[Optional[tuple[int, int]], Optional[str]]:
    m = _RE_DUMP.search(text)
    if not m:
        return None, None
    try:
        wh = (int(m.group(2)), int(m.group(3)))
    except ValueError:
        wh = None
    codec = m.group(1)
    # dump 里的 codec 可能带像素格式后缀，取第一段
    codec = codec.split("/")[0] if codec else None
    return wh, codec
