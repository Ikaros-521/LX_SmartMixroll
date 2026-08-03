#!/usr/bin/env python3
"""一键启动开发环境：同时拉起后端 (uvicorn) 和前端 (vite)。

Ctrl+C 退出时自动关闭两个进程。

用法:
    python scripts/dev.py
    python scripts/dev.py --backend-only
    python scripts/dev.py --frontend-only
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"

IS_WIN = os.name == "nt"
PYTHON = sys.executable
VENV_PY = (
    BACKEND / ".venv" / "Scripts" / "python.exe"
    if IS_WIN
    else BACKEND / ".venv" / "bin" / "python"
)


def log(tag: str, msg: str) -> None:
    print(f"[{tag}] {msg}", flush=True)


def main() -> int:
    args = set(sys.argv[1:])
    backend_only = "--backend-only" in args
    frontend_only = "--frontend-only" in args

    procs: list[subprocess.Popen] = []

    try:
        if not frontend_only:
            py = str(VENV_PY) if VENV_PY.exists() else PYTHON
            log("backend", f"启动 uvicorn (python={py})")
            procs.append(
                subprocess.Popen(
                    [py, "-m", "uvicorn", "app.main:app", "--reload", "--host", "127.0.0.1", "--port", "8000"],
                    cwd=str(BACKEND),
                )
            )

        if not backend_only:
            # 默认用 npm（无 build script 限制，避免 pnpm ignored builds 问题）。
            # 如果存在 pnpm-lock.yaml 则改用 pnpm。
            import shutil as _sh
            use_pnpm = (FRONTEND / "pnpm-lock.yaml").exists() and _sh.which("pnpm")
            npm = "pnpm" if use_pnpm else "npm"
            cmd = [npm, "dev"] if use_pnpm else [npm, "run", "dev"]
            log("frontend", f"启动 vite ({' '.join(cmd)})")
            procs.append(
                subprocess.Popen(
                    cmd,
                    cwd=str(FRONTEND),
                    shell=IS_WIN,
                )
            )

        log("info", "按 Ctrl+C 停止所有服务")
        log("info", "后端 API 文档: http://127.0.0.1:8000/docs")
        log("info", "前端界面:     http://localhost:5173")

        # 等待任一进程退出
        while True:
            for p in procs:
                if p.poll() is not None:
                    log("warn", f"进程 {p.pid} 已退出 (code={p.returncode})")
                    return p.returncode or 0
            time.sleep(0.5)

    except KeyboardInterrupt:
        log("info", "收到 Ctrl+C，正在停止...")
        return 0
    finally:
        for p in procs:
            if p.poll() is None:
                try:
                    if IS_WIN:
                        p.send_signal(signal.CTRL_BREAK_EVENT)
                    p.terminate()
                except Exception:
                    pass
        for p in procs:
            try:
                p.wait(timeout=5)
            except Exception:
                p.kill()


if __name__ == "__main__":
    sys.exit(main())
