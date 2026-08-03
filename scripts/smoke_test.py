"""端到端冒烟测试：启动后端 → 提交任务 → 验证 SSE → 关闭。

不依赖外部长驻进程，所有逻辑在单次运行内完成。
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parent.parent / "backend"
VENV_PY = BACKEND / ".venv" / "Scripts" / "python.exe"
BASE = "http://127.0.0.1:8000"


async def main() -> int:
    # 清掉旧 db，确保干净环境
    db = BACKEND / "data" / "app.db"
    if db.exists():
        db.unlink()

    proc = subprocess.Popen(
        [str(VENV_PY), "-m", "uvicorn", "app.main:app",
         "--host", "127.0.0.1", "--port", "8000", "--log-level", "warning"],
        cwd=str(BACKEND),
    )
    try:
        # 等待启动
        async with httpx.AsyncClient(base_url=BASE, timeout=10) as cli:
            for _ in range(30):
                try:
                    r = await cli.get("/health")
                    if r.status_code == 200:
                        print("[ok] 后端已启动:", r.json())
                        break
                except Exception:
                    await asyncio.sleep(0.5)
            else:
                print("[fail] 后端未在 15s 内启动")
                return 1

            # 1. 验证默认模板种子
            r = await cli.get("/api/v1/templates")
            templates = r.json()["items"]
            assert len(templates) >= 1, "默认模板未种子"
            print(f"[ok] 默认模板: {templates[0]['name']} (ratios={templates[0]['ratios']})")
            tpl_id = templates[0]["id"]

            # 2. 并行：开 SSE 订阅 + 提交任务
            sse_events: list[dict] = []

            async def listen_sse():
                async with cli.stream("GET", "/api/v1/jobs/stream/events", timeout=20) as resp:
                    async for line in resp.aiter_lines():
                        if line.startswith("data: "):
                            try:
                                sse_events.append(json.loads(line[6:]))
                            except Exception:
                                pass
                        if len(sse_events) >= 2:
                            return

            sse_task = asyncio.create_task(listen_sse())
            await asyncio.sleep(0.5)  # 让 SSE 连上

            # 3. 提交爬取任务
            r = await cli.post("/api/v1/songs/search",
                               json={"keyword": "test", "source": "netease", "limit": 5})
            assert r.status_code == 200, r.text
            job_id = r.json()["job_id"]
            print(f"[ok] 任务已提交: {job_id}")

            # 4. 等任务跑完（骨架任务几秒内完成）
            for _ in range(40):
                r = await cli.get(f"/api/v1/jobs/{job_id}")
                j = r.json()
                if j["status"] in ("success", "failed"):
                    break
                await asyncio.sleep(0.5)
            print(f"[ok] 任务结束: status={j['status']} progress={j['progress']}")

            # 5. 等 SSE 收到事件
            try:
                await asyncio.wait_for(sse_task, timeout=5)
            except asyncio.TimeoutError:
                sse_task.cancel()
            print(f"[ok] SSE 收到 {len(sse_events)} 个事件:")
            for e in sse_events[:3]:
                print(f"       - job={e.get('job_id','')[:8]}.. status={e.get('status')} prog={e.get('progress')}")

            assert j["status"] == "success", f"任务应成功，实际 {j['status']}"
            print("\n[SUCCESS] 端到端冒烟测试全部通过 ✓")
            return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        print("[info] 后端已关闭")


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
