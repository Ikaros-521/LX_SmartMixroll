"""发布任务 runner（主进程侧）：拉起 worker 子进程并监控。

职责：
1. 收到发布请求 → 生成 task.json → asyncio.create_subprocess_exec 拉起 worker
2. 异步逐行读 stdout，解析 PROGRESS 行回调进度
3. 子进程结束按 returncode + result.json 判定最终状态
4. 提供取消能力（kill 子进程）

实现说明：用 asyncio.create_subprocess_exec（当前项目 main.py 已锁 WindowsProactorEventLoopPolicy，
子进程支持可用）。参考项目用 subprocess.Popen + 后台线程是因为其 SelectorEventLoop 不支持
子进程传输——本项目无此限制，故采用更简洁的纯协程方案。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from app.core.config import BACKEND_DIR
from app.services.publish.browser.types import PublishTaskPayload

logger = logging.getLogger("publisher.runner")

# 运行中的子进程注册表：task_id -> ProcessHandle（用于取消）
_running: dict[str, "ProcessHandle"] = {}


@dataclass
class ProcessHandle:
    """一个 worker 子进程的句柄。"""
    task_id: str
    proc: asyncio.subprocess.Process
    log_lines: list[str] = field(default_factory=list)
    cancelled: bool = False


def _worker_cmd(extra_args: list[str]) -> list[str]:
    """构造 worker 子进程命令。

    子进程入口：python -m app.services.publish.bili_worker <mode> <args>
    （bili_worker 内部按 argv 分流 --publisher-worker / --publisher-login）
    """
    return [sys.executable, "-m", "app.services.publish.bili_worker", *extra_args]


def _tasks_dir() -> Path:
    """task.json / result.json 临时目录：<media_dir>/publish_tasks/。"""
    from app.core.config import settings
    d = settings.media_dir / "publish_tasks"
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_task_json(payload: PublishTaskPayload) -> Path:
    """把任务载荷写到 task.json，返回路径。"""
    d = _tasks_dir()
    path = d / f"task_{payload.task_id}.json"
    path.write_text(
        json.dumps(payload.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path


def read_result_json(task_id: str) -> Optional[dict]:
    """读 result.json（worker 结束后写）。"""
    path = _tasks_dir() / f"result_{task_id}.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def is_running(task_id: str) -> bool:
    h = _running.get(task_id)
    return h is not None and h.proc.returncode is None


def cancel(task_id: str) -> bool:
    """取消任务：kill 子进程。返回是否成功发出 kill。"""
    h = _running.get(task_id)
    if h is None or h.proc.returncode is not None:
        return False
    h.cancelled = True
    try:
        h.proc.kill()
        return True
    except ProcessLookupError:
        return False
    except Exception as exc:
        logger.warning("kill 子进程失败 task_id=%s: %s", task_id, exc)
        return False


async def start_worker(
    payload: PublishTaskPayload,
    on_progress=None,
    on_complete=None,
) -> None:
    """拉起 worker 子进程并监控到结束。

    用 asyncio.create_subprocess_exec + 协程逐行读 stdout。
    cwd 必须是 backend/ 根，以便子进程 import app.* 生效。

    Args:
        payload: 任务载荷（会先写 task.json）
        on_progress: async 回调 (task_id, progress_dict) -> None，每收到一行进度调用
        on_complete: async 回调 (task_id, status, result_dict_or_none) -> None
    """
    task_id = payload.task_id
    task_json = write_task_json(payload)

    cmd = _worker_cmd(["--publisher-worker", str(task_json)])
    try:
        # CREATE_NO_WINDOW 隐藏 Windows 控制台窗口；cwd=backend 保证 import app.* 可用
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=str(BACKEND_DIR),
            env=_worker_env(payload),
        )
    except Exception as exc:
        logger.exception("启动 worker 失败 task_id=%s", task_id)
        if on_complete:
            await _maybe_await(on_complete, task_id, "failed", {"error": f"启动子进程失败: {exc}"})
        return

    handle = ProcessHandle(task_id=task_id, proc=proc)
    _running[task_id] = handle
    logger.info("worker 已启动 task_id=%s pid=%s", task_id, proc.pid)

    final_status = "failed"
    try:
        assert proc.stdout is not None
        async for raw in proc.stdout:
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            if not line:
                continue
            handle.log_lines.append(line)

            if line.startswith("PROGRESS "):
                try:
                    prog = json.loads(line[len("PROGRESS "):])
                    if on_progress:
                        await _maybe_await(on_progress, task_id, prog)
                except json.JSONDecodeError:
                    logger.debug("无法解析进度行: %s", line)
            elif on_progress:
                await _maybe_await(on_progress, task_id, {"log": line})

        await proc.wait()

        if handle.cancelled:
            final_status = "cancelled"
        else:
            result = read_result_json(task_id)
            if result:
                final_status = result.get("status", "failed")
            else:
                # result.json 缺失：按 returncode 兜底
                final_status = "succeeded" if proc.returncode == 0 else "failed"
    except asyncio.CancelledError:
        # 外部取消（如 task_manager.cancel）：确保子进程被回收
        handle.cancelled = True
        try:
            proc.kill()
        except Exception:
            pass
        final_status = "cancelled"
        raise
    except Exception:
        logger.exception("监控 worker 异常 task_id=%s", task_id)
        final_status = "failed"
    finally:
        _running.pop(task_id, None)
        result = read_result_json(task_id) if not handle.cancelled else None
        if on_complete:
            await _maybe_await(on_complete, task_id, final_status, result)


def _worker_env(payload: PublishTaskPayload) -> dict[str, str]:
    """子进程环境变量：继承父进程 + 设 PYTHONIOENCODING（Windows 中文 stdout）。

    发布 worker 的超时经 task.json（payload.timeouts）传递，不依赖环境变量；
    headless 经 os.environ 由 worker 自行写入。此处仅保证基础环境。
    """
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


async def start_login_worker(platform: str, account: str, on_complete=None,
                             timeouts: dict | None = None) -> None:
    """拉起登录子进程（--publisher-login）。

    登录流程会弹出可见浏览器窗口供用户扫码，结束后回调。

    Args:
        timeouts: 各阶段超时（秒）。None 时主进程已通过 settings_store 回写
                  settings 单例，但子进程是独立进程，故需显式传入。
                  经 PUBLISH_TIMEOUTS_JSON 环境变量传给子进程。
    """
    cmd = _worker_cmd(["--publisher-login", platform, account])

    env = _worker_env_simple()
    if timeouts:
        env["PUBLISH_TIMEOUTS_JSON"] = json.dumps(timeouts)

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=str(BACKEND_DIR),
            env=env,
        )
    except Exception as exc:
        logger.exception("启动登录 worker 失败 platform=%s", platform)
        if on_complete:
            await _maybe_await(on_complete, platform, account, False, str(exc))
        return

    logger.info("登录 worker 已启动 platform=%s account=%s pid=%s", platform, account, proc.pid)

    # 登录用临时 handle 复用注册表（便于取消）
    handle = ProcessHandle(task_id=f"login-{platform}", proc=proc)
    _running[handle.task_id] = handle
    log_buf: list[str] = []
    try:
        assert proc.stdout is not None
        async for raw in proc.stdout:
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            if not line:
                continue
            log_buf.append(line)
            # 实时把登录子进程输出打到主进程日志：
            # 登录是 fire-and-forget（API 立即返回 200），若子进程启动即崩溃
            # （如 patchright 未安装），不实时透出则后端日志毫无线索。
            if line.startswith("PROGRESS "):
                logger.info("[login-%s/%s] %s", platform, account, line[len("PROGRESS "):].strip())
            else:
                # 普通日志行 / 异常 traceback 全部透出，方便排查
                logger.info("[login-%s/%s] %s", platform, account, line)
        await proc.wait()
        success = proc.returncode == 0
        if not success:
            logger.warning(
                "登录 worker 非正常退出 platform=%s account=%s code=%s\n%s",
                platform, account, proc.returncode, "\n".join(log_buf[-30:]),
            )
        if on_complete:
            await _maybe_await(on_complete, platform, account, success, "\n".join(log_buf[-20:]))
    except asyncio.CancelledError:
        try:
            proc.kill()
        except Exception:
            pass
        raise
    except Exception as exc:
        logger.exception("监控登录 worker 异常 platform=%s", platform)
        if on_complete:
            await _maybe_await(on_complete, platform, account, False, str(exc))
    finally:
        _running.pop(handle.task_id, None)


def _worker_env_simple() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


async def preflight() -> None:
    """发布前环境自检：确认 patchright 可导入 + 浏览器内核可启动。

    在 API 层同步调用（拉子进程之前），让「缺依赖」这类环境问题能立即
    以 400 返回前端，而不是 fire-and-forget 后子进程静默崩溃、用户傻等
    浏览器弹出。耗时约 2~4 秒（启动浏览器），仅登录/发布请求触发。

    raises RuntimeError: 自检失败，message 描述具体原因。
    """
    try:
        from patchright.async_api import async_playwright
    except ImportError:
        raise RuntimeError(
            "patchright 未安装。请在 backend 目录执行：pip install patchright"
        )

    from app.services.publish.browser._browser import build_launch_kwargs, read_publish_proxy_config, resolve_browser
    resolved = resolve_browser()
    proxy = await read_publish_proxy_config()
    launch_kwargs = build_launch_kwargs(resolved, headless=True, proxy=proxy)
    try:
        async with async_playwright() as p:
            # 只验证内核可启动，不做完整 new_page+goto（那会让请求多等数秒）。
            # launch 成功即证明内核可用 + 依赖完整。
            browser = await p.chromium.launch(**launch_kwargs)
            await browser.close()
    except Exception as exc:
        from app.services.publish.browser._browser import is_ready
        hint = ""
        if not is_ready():
            hint = "（未检测到本地 Chrome/Edge，且包内 Chromium 不可用。"
            hint += "请执行：patchright install chromium）"
        raise RuntimeError(
            f"浏览器启动失败：{type(exc).__name__}: {exc}{hint}"
        )


async def _maybe_await(fn, *args):
    """回调可能是 sync 或 async，统一处理。"""
    if fn is None:
        return
    r = fn(*args)
    if asyncio.iscoroutine(r):
        await r
