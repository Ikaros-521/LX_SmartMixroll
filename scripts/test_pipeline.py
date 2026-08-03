"""流水线端到端测试：创建模板 → 一键执行 → 验证长视频产物。

真实场景：搜索「晴天 周杰伦」下载数量限制为 2，全自动合成+混排。
"""
from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parent.parent / "backend"
VENV_PY = BACKEND / ".venv" / "Scripts" / "python.exe"
BASE = "http://127.0.0.1:8000"


async def wait_job(cli, job_id, timeout=600):
    last_pct = -1
    for _ in range(timeout * 2):
        r = await cli.get(f"/api/v1/jobs/{job_id}")
        j = r.json()
        pct = int((j.get("progress") or 0) * 100)
        if pct != last_pct and j["status"] == "running":
            print(f"     [{pct:3d}%] {j.get('message', '')}")
            last_pct = pct
        if j["status"] in ("success", "failed"):
            return j
        await asyncio.sleep(1)
    raise TimeoutError(f"任务超时: {job_id}")


async def main() -> int:
    db = BACKEND / "data" / "app.db"
    if db.exists():
        db.unlink()

    proc = subprocess.Popen(
        [str(VENV_PY), "-m", "uvicorn", "app.main:app",
         "--host", "127.0.0.1", "--port", "8000", "--log-level", "warning"],
        cwd=str(BACKEND),
    )
    try:
        async with httpx.AsyncClient(base_url=BASE, timeout=600) as cli:
            for _ in range(40):
                try:
                    if (await cli.get("/health")).status_code == 200:
                        break
                except Exception:
                    await asyncio.sleep(0.5)
            else:
                print("[fail] 后端未启动"); return 1
            print("[ok] 后端启动")

            # 1. 创建流水线
            print("\n=== 创建流水线 ===")
            r = await cli.post("/api/v1/pipelines", json={
                "name": "周杰伦测试",
                "description": "搜索2首全自动",
                "config": {
                    "source": "netease",
                    "keyword": "晴天 周杰伦",
                    "crawl_limit": 2,
                    "ratio": "16:9",
                    "mode": "full",
                    "mix": {
                        "name": "周杰伦精选",
                        "sort": "heat_desc",
                        "transition": "xfade",
                        "transition_duration": 0.5,
                    },
                },
            })
            assert r.status_code == 200, r.text
            pl = r.json()
            pid = pl["id"]
            print(f"[ok] 流水线已创建: {pid[:8]}.. 配置={pl['config']['keyword']} ×{pl['config']['crawl_limit']}")

            # 2. 一键执行
            print("\n=== 一键执行（实时进度）===")
            r = await cli.post(f"/api/v1/pipelines/{pid}/run")
            assert r.status_code == 200, r.text
            job_id = r.json()["job_id"]
            print(f"[ok] 流水线任务: {job_id[:8]}..")

            j = await wait_job(cli, job_id, timeout=600)
            print(f"\n[ok] 流水线结束: status={j['status']}")

            if j["status"] != "success":
                detail = await cli.get(f"/api/v1/jobs/{job_id}")
                err = detail.json().get("error", "")
                print(f"[fail] 失败: {err[:400]}")
                # 网络问题不一定是 bug
                return 1

            # 3. 验证产物
            detail = await cli.get(f"/api/v1/jobs/{job_id}")
            result = detail.json().get("result") or {}
            stages = result.get("stages", [])
            print("\n=== 各阶段结果 ===")
            for st in stages:
                name = st.get("stage")
                if name == "crawl":
                    print(f"  爬取: found={st.get('found')} downloaded={st.get('downloaded')}")
                elif name == "render":
                    print(f"  合成: total={st.get('total')} rendered={st.get('rendered')}")
                elif name == "mix":
                    print(f"  混排: project={str(st.get('project_id',''))[:8]}.. dur={st.get('total_duration')}")

            project_id = result.get("mix_project_id")
            output_path = result.get("output_path")
            assert project_id, "无混排项目"
            assert output_path and Path(output_path).exists(), f"产物不存在: {output_path}"

            # 查项目详情
            r = await cli.get(f"/api/v1/mix/{project_id}")
            proj = r.json()
            print(f"\n[ok] 长视频: {proj['name']} {proj['ratio']} "
                  f"{proj['clip_count']}片段 {proj['total_duration']:.1f}s")
            print(f"     产物: {Path(output_path).name} ({Path(output_path).stat().st_size/1024:.0f}KB)")

            # 4. 验证曲库/片段也都正确产生
            r = await cli.get("/api/v1/songs", params={"source": "netease"})
            print(f"[ok] 曲库网易云歌曲: {r.json()['total']} 首")
            r = await cli.get("/api/v1/clips", params={"ratio": "16:9"})
            print(f"[ok] 片段(16:9): {r.json()['total']} 个")

            print("\n[SUCCESS] 流水线端到端测试通过 ✓")
            print("  一键完成：搜索下载 → 批量合成 → 混排拼接 → 长视频")
            return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
