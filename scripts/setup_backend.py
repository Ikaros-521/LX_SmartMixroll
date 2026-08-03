#!/usr/bin/env python3
"""后端初始化：创建 venv + 安装依赖。可重复运行。"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
IS_WIN = sys.platform == "win32"


def main() -> int:
    venv = BACKEND / ".venv"
    py = venv / ("Scripts/python.exe" if IS_WIN else "bin/python")

    if not py.exists():
        print(f"[setup] 创建 venv: {venv}")
        subprocess.check_call([sys.executable, "-m", "venv", str(venv)])
    else:
        print(f"[setup] venv 已存在: {venv}")

    print("[setup] 升级 pip")
    subprocess.check_call([str(py), "-m", "pip", "install", "--upgrade", "pip", "-q"])

    print("[setup] 安装 requirements.txt")
    req = BACKEND / "requirements.txt"
    subprocess.check_call([str(py), "-m", "pip", "install", "-r", str(req), "-q"])

    print("[setup] 完成。后端 python:", py)
    return 0


if __name__ == "__main__":
    sys.exit(main())
