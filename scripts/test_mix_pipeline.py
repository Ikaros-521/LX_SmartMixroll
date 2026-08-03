"""混排管线端到端集成测试。

完整流程：
  生成 3 段不同测试音频 → 导入 3 首歌 → 合成 3 个片段 →
  创建混排项目 → 预览选片 → 拼接成长视频 → 验证产物时长

测试两种转场：none（concat demuxer）和 xfade（交叉淡化）。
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
DATA = BACKEND / "data" / "_mix_test"


async def gen_test_audio(out_path: Path, freq: float, duration: float = 8.0) -> None:
    """生成不同频率的测试音频（便于区分）。"""
    from app.tasks.ffmpeg import run_ffmpeg
    res = await run_ffmpeg(
        ["-f", "lavfi", "-i", f"sine=frequency={freq}:duration={duration}",
         "-af", "volume=0.3", "-c:a", "libmp3lame", "-b:a", "128k",
         "-t", str(duration), str(out_path)],
        total_duration=duration, label=f"gen_{out_path.stem}",
    )
    assert res.success, f"生成 {out_path} 失败"


async def wait_job(cli: httpx.AsyncClient, job_id: str, timeout: int = 120) -> dict:
    """轮询任务直到结束。"""
    for _ in range(timeout * 2):
        r = await cli.get(f"/api/v1/jobs/{job_id}")
        j = r.json()
        if j["status"] in ("success", "failed"):
            return j
        await asyncio.sleep(0.5)
    raise TimeoutError(f"任务 {job_id} 超时未完成")


async def main() -> int:
    # 干净环境
    db = BACKEND / "data" / "app.db"
    if db.exists():
        db.unlink()

    proc = subprocess.Popen(
        [str(VENV_PY), "-m", "uvicorn", "app.main:app",
         "--host", "127.0.0.1", "--port", "8000", "--log-level", "warning"],
        cwd=str(BACKEND),
    )
    try:
        async with httpx.AsyncClient(base_url=BASE, timeout=120) as cli:
            # 等启动
            for _ in range(40):
                try:
                    if (await cli.get("/health")).status_code == 200:
                        break
                except Exception:
                    await asyncio.sleep(0.5)
            else:
                print("[fail] 后端未启动"); return 1
            print("[ok] 后端启动")

            sys.path.insert(0, str(BACKEND))
            DATA.mkdir(parents=True, exist_ok=True)

            # 1. 生成 3 段不同音频 + 导入 3 首歌
            songs_data = [
                ("SongA", 330, "Pop"),
                ("SongB", 440, "Rock"),
                ("SongC", 550, "Pop"),
            ]
            song_ids: list[str] = []
            for name, freq, style in songs_data:
                audio = DATA / f"{name}.mp3"
                if not audio.exists():
                    await gen_test_audio(audio, freq)
                r = await cli.post("/api/v1/songs/import-local", json={
                    "file_path": str(audio), "title": name,
                    "artist": f"Artist{name}", "style": style,
                    "copy": True,
                })
                assert r.status_code == 200, r.text
                song_ids.append(r.json()["id"])
                print(f"[ok] 导入 {name} (style={style}) id={r.json()['id'][:8]}..")

            # 2. 合成 3 个片段（都 16:9）
            clip_ids: list[str] = []
            for sid, name in zip(song_ids, ["SongA", "SongB", "SongC"]):
                r = await cli.post("/api/v1/clips/render", json={
                    "song_id": sid, "ratio": "16:9", "mode": "full",
                })
                assert r.status_code == 200, r.text
                clip_ids.append(r.json()["clip_id"])
                print(f"[ok] 提交合成 {name}")

            # 等所有合成完成
            for cid in clip_ids:
                for _ in range(120):
                    r = await cli.get(f"/api/v1/clips/{cid}")
                    c = r.json()
                    if c["status"] in ("ready", "error"):
                        break
                    await asyncio.sleep(0.5)
                assert c["status"] == "ready", f"片段 {cid} 合成失败: {c.get('error')}"
            print(f"[ok] {len(clip_ids)} 个片段就绪")

            # 3. 创建混排项目（xfade 转场，最多 3 个）
            r = await cli.post("/api/v1/mix", json={
                "name": "MixTest",
                "ratio": "16:9",
                "rule": {
                    "filter": {"ratio": "16:9"},
                    "sort": "title_asc",
                    "max_count": 3,
                    "transition": "xfade",
                    "transition_duration": 0.5,
                },
            })
            assert r.status_code == 200, r.text
            project = r.json()
            pid = project["id"]
            print(f"[ok] 创建混排项目: {pid[:8]}..")

            # 4. 预览选片
            r = await cli.post(f"/api/v1/mix/{pid}/preview")
            assert r.status_code == 200, r.text
            preview = r.json()
            print(f"[ok] 预览: 选中 {preview['count']} 个片段, 总时长 {preview['total_duration']:.1f}s")
            assert preview["count"] == 3, f"应选 3 个，实际 {preview['count']}"
            for it in preview["items"]:
                print(f"     #{it['order']} {it['title']} ({it['duration']:.1f}s) trans={it['transition']}")

            # 5. 拼接（xfade）
            r = await cli.post(f"/api/v1/mix/{pid}/render")
            assert r.status_code == 200, r.text
            job_id = r.json()["job_id"]
            j = await wait_job(cli, job_id, timeout=180)
            assert j["status"] == "success", f"xfade 拼接失败: {j.get('error')}"
            print(f"[ok] xfade 拼接完成")

            # 验证产物
            r = await cli.get(f"/api/v1/mix/{pid}")
            proj = r.json()
            print(f"[ok] 产物: status={proj['status']} dur={proj['total_duration']:.1f}s "
                  f"clips={proj['clip_count']} path={Path(proj['output_path']).name}")
            assert proj["status"] == "ready"
            assert proj["clip_count"] == 3
            assert proj["total_duration"] > 20  # 3×8s - 2×0.5s ≈ 23s
            assert Path(proj["output_path"]).exists()

            # 6. 第二个项目：none 转场（concat demuxer）
            r = await cli.post("/api/v1/mix", json={
                "name": "MixTestNone",
                "ratio": "16:9",
                "rule": {
                    "filter": {"ratio": "16:9"}, "sort": "heat_desc",
                    "max_count": 2, "transition": "none",
                },
            })
            pid2 = r.json()["id"]
            r = await cli.post(f"/api/v1/mix/{pid2}/render")
            j = await wait_job(cli, r.json()["job_id"], timeout=120)
            assert j["status"] == "success", f"none 拼接失败: {j.get('error')}"
            r = await cli.get(f"/api/v1/mix/{pid2}")
            proj2 = r.json()
            print(f"[ok] none 转场: dur={proj2['total_duration']:.1f}s clips={proj2['clip_count']}")
            assert proj2["clip_count"] == 2
            assert proj2["total_duration"] > 15  # 2×8s = 16s

            print("\n[SUCCESS] 混排管线集成测试全部通过 ✓")
            print(f"  xfade 产物: {proj['output_path']}")
            print(f"  none 产物:  {proj2['output_path']}")
            return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
