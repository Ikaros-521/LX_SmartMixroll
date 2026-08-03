#!/usr/bin/env python3
"""环境自检：检查 Python / Node / ffmpeg / venv / 依赖是否就绪。"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"

IS_WIN = os.name == "nt"

GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
RESET = "\033[0m"


def ok(msg: str) -> None:
    print(f"  {GREEN}✓{RESET} {msg}")


def fail(msg: str) -> None:
    print(f"  {RED}✗{RESET} {msg}")


def warn(msg: str) -> None:
    print(f"  {YELLOW}!{RESET} {msg}")


def run(cmd: list[str], quiet: bool = True) -> tuple[int, str]:
    try:
        r = subprocess.run(
            cmd, capture_output=quiet, text=True, encoding="utf-8", errors="ignore"
        )
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except FileNotFoundError:
        return -1, ""


def section(title: str) -> None:
    print(f"\n{YELLOW}=== {title} ==={RESET}")


def main() -> int:
    issues = 0

    section("基础工具链")
    # Python
    rc, out = run([sys.executable, "--version"])
    if rc == 0:
        ok(f"Python: {out.strip()}")
    else:
        fail("Python 未找到"); issues += 1

    # Node
    rc, out = run(["node", "--version"])
    if rc == 0:
        ok(f"Node: {out.strip()}")
    else:
        fail("Node 未找到（前端需要）"); issues += 1

    # 包管理器（npm 或 pnpm）。Windows 下是 .cmd，必须 shell=True 才能找到
    def shell_version(cmd: str) -> tuple[int, str]:
        r = subprocess.run(
            f'"{cmd}" --version', capture_output=True, text=True, shell=True,
            encoding="utf-8", errors="ignore",
        )
        return r.returncode, (r.stdout or "").strip()

    rc, out = shell_version("npm.cmd" if IS_WIN else "npm")
    if rc == 0:
        ok(f"npm: {out or '可用'}")
    else:
        fail("npm 未找到（前端需要）"); issues += 1

    rc, out = shell_version("pnpm.cmd" if IS_WIN else "pnpm")
    if rc == 0:
        ok(f"pnpm: {out or '可用'}（可选，本项目默认用 npm）")

    section("FFmpeg")
    # 优先读 backend/.env
    env_file = BACKEND / ".env"
    ffmpeg_bin = "ffmpeg"
    ffprobe_bin = "ffprobe"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("FFMPEG_BIN="):
                ffmpeg_bin = line.split("=", 1)[1].strip()
            if line.startswith("FFPROBE_BIN="):
                ffprobe_bin = line.split("=", 1)[1].strip()

    rc, out = run([ffmpeg_bin, "-version"])
    if rc == 0:
        first = out.splitlines()[0] if out else ""
        # 检查是否支持 libass（字幕烧录必需）
        has_libass = "enable-libass" in out
        ok(f"ffmpeg: {first[:80]}")
        if has_libass:
            ok("ffmpeg 支持 libass（字幕烧录就绪）")
        else:
            warn("ffmpeg 不支持 libass，歌词字幕烧录将不可用，建议用 full build")
    else:
        # 回退查 PATH
        if shutil.which("ffmpeg"):
            warn(f"配置的 ffmpeg 路径无效，但 PATH 中找到: {shutil.which('ffmpeg')}")
        else:
            fail(f"ffmpeg 未找到（配置: {ffmpeg_bin}）"); issues += 1

    rc, _ = run([ffprobe_bin, "-version"])
    if rc == 0:
        ok("ffprobe 可用")
    else:
        fail(f"ffprobe 未找到（配置: {ffprobe_bin}）"); issues += 1

    section("后端 venv 与依赖")
    venv_py = BACKEND / ".venv" / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
    if venv_py.exists():
        ok(f"venv 存在: {venv_py}")
        rc, _ = run([str(venv_py), "-c", "import fastapi, sqlalchemy, aiosqlite"])
        if rc == 0:
            ok("后端核心依赖已安装")
        else:
            fail("后端核心依赖缺失，请运行: .venv/Scripts/python -m pip install -r requirements.txt")
            issues += 1
    else:
        warn("后端 venv 未创建，请运行 scripts/setup_backend.*")

    section("前端依赖")
    if (FRONTEND / "node_modules").exists():
        # 检测 esbuild 是否正确安装（关键依赖）
        esbuild_ok = (FRONTEND / "node_modules" / "esbuild" / "bin" / "esbuild").exists()
        if esbuild_ok:
            ok("前端 node_modules 存在，esbuild 就绪")
        else:
            warn("前端 node_modules 存在但 esbuild 缺失，建议: cd frontend && rm -rf node_modules && npm install")
    else:
        warn("前端依赖未安装，请运行: cd frontend && npm install")

    section("配置")
    if env_file.exists():
        ok(".env 存在")
    else:
        warn(".env 不存在，可从 .env.example 复制")

    print()
    if issues:
        print(f"{RED}发现 {issues} 个问题，请按提示修复。{RESET}")
        return 1
    print(f"{GREEN}环境就绪！{RESET}")
    print(f"启动后端: {venv_py} -m uvicorn app.main:app --reload --port 8000")
    print("启动前端: cd frontend && npm run dev")
    print("一键启动: python scripts/dev.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
