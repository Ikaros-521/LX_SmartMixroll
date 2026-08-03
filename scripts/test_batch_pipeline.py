"""阶段3增强功能集成测试：批量合成 + 高潮检测 + 自定义排序。

流程：
  导入 4 首歌 → 批量合成(2首full + 1首high_chorus) →
  创建项目(custom排序) → 更新规则为自定义顺序 → 预览验证 → 拼接
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import urllib.parse
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parent.parent / "backend"
VENV_PY = BACKEND / ".venv" / "Scripts" / "python.exe"
BASE = "http://127.0.0.1:8000"
DATA = BACKEND / "data" / "_batch_test"


async def gen_audio(out: Path, freq: float, dur: float, vol: float = 0.3) -> None:
    from app.tasks.ffmpeg import run_ffmpeg
    res = await run_ffmpeg(
        ["-f", "lavfi", "-i", f"sine=frequency={freq}:duration={dur}",
         "-af", f"volume={vol}", "-c:a", "libmp3lame", "-b:a", "128k",
         "-t", str(dur), str(out)],
        total_duration=dur, label=f"gen_{out.stem}",
    )
    assert res.success


async def wait_job(cli, job_id, timeout=120):
    for _ in range(timeout * 2):
        r = await cli.get(f"/api/v1/jobs/{job_id}")
        j = r.json()
        if j["status"] in ("success", "failed"):
            return j
        await asyncio.sleep(0.5)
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
        async with httpx.AsyncClient(base_url=BASE, timeout=120) as cli:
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

            # 1. 导入 3 首歌
            songs = []
            for name, freq, dur in [("Alpha", 330, 12), ("Beta", 440, 15), ("Gamma", 550, 35)]:
                audio = DATA / f"{name}.mp3"
                if not audio.exists():
                    await gen_audio(audio, freq, dur)
                r = await cli.post("/api/v1/songs/import-local", json={
                    "file_path": str(audio), "title": name, "copy": True,
                })
                assert r.status_code == 200, r.text
                songs.append(r.json())
                print(f"[ok] 导入 {name} ({dur}s)")

            # 2. 批量合成（2首full + 高潮检测的1首单独测）
            print("\n=== 批量合成（3首 full 模式）===")
            r = await cli.post("/api/v1/clips/render-batch", json={
                "song_ids": [s["id"] for s in songs],
                "ratio": "16:9", "mode": "full",
            })
            assert r.status_code == 200, r.text
            batch = r.json()
            print(f"[ok] 批量提交: 创建 {batch['total']} 个, 跳过 {len(batch['skipped'])} 个")
            assert batch["total"] == 3

            # 等所有合成完成
            for job_id in batch["job_ids"]:
                j = await wait_job(cli, job_id, timeout=180)
                assert j["status"] == "success", f"合成失败: {j.get('error')}"
            print("[ok] 3 个 full 片段全部完成")

            # 3. 高潮检测：单独合成一首 high_chorus
            print("\n=== 高潮检测（Gamma - high_chorus）===")
            r = await cli.post("/api/v1/clips/render", json={
                "song_id": songs[2]["id"], "ratio": "16:9", "mode": "high_chorus",
            })
            assert r.status_code == 200
            j = await wait_job(cli, r.json()["job_id"], timeout=120)
            assert j["status"] == "success", f"高潮合成失败: {j.get('error')}"
            r = await cli.get(f"/api/v1/clips/{r.json()['clip_id']}")
            chorus_clip = r.json()
            print(f"[ok] 高潮片段: dur={chorus_clip['duration']:.1f}s (原 {songs[2]['duration']}s, 截取了副歌)")
            # Gamma 35s，截取后应明显短于原时长（约 20s）
            assert chorus_clip["duration"] < songs[2]["duration"] - 5

            # 4. 重复批量合成测试 skip_existing
            print("\n=== skip_existing 测试（再批量一次，应全跳过）===")
            r = await cli.post("/api/v1/clips/render-batch", json={
                "song_ids": [s["id"] for s in songs],
                "ratio": "16:9", "mode": "full", "skip_existing": True,
            })
            batch2 = r.json()
            print(f"[ok] 第二次批量: 创建 {batch2['total']} 个, 跳过 {len(batch2['skipped'])} 个")
            assert batch2["total"] == 0
            assert len(batch2["skipped"]) == 3

            # 5. 创建项目 + 自定义排序
            print("\n=== 拖拽排序（自定义顺序）===")
            r = await cli.post("/api/v1/mix", json={
                "name": "BatchMix", "ratio": "16:9",
                "rule": {"filter": {"ratio": "16:9"}, "sort": "title_asc", "max_count": 3},
            })
            pid = r.json()["id"]
            print(f"[ok] 创建项目: {pid[:8]}..")

            # 初始预览（应按标题升序：Alpha, Beta, Gamma）
            r = await cli.post(f"/api/v1/mix/{pid}/preview")
            initial = r.json()
            print(f"[ok] 初始顺序: {[it['title'] for it in initial['items']]}")
            assert [it["title"] for it in initial["items"]] == ["Alpha", "Beta", "Gamma"]

            # 反转顺序写回规则（模拟拖拽排序）
            reversed_clip_ids = list(reversed([it["clip_id"] for it in initial["items"]]))
            r = await cli.patch(f"/api/v1/mix/{pid}", json={
                "rule": {
                    "filter": {"ratio": "16:9"},
                    "sort": "custom",
                    "custom_order": reversed_clip_ids,
                    "transition": "xfade", "transition_duration": 0.5,
                },
            })
            assert r.status_code == 200, r.text

            # 再次预览（应按反转顺序：Gamma, Beta, Alpha）
            r = await cli.post(f"/api/v1/mix/{pid}/preview")
            reordered = r.json()
            print(f"[ok] 拖拽后顺序: {[it['title'] for it in reordered['items']]}")
            assert [it["title"] for it in reordered["items"]] == ["Gamma", "Beta", "Alpha"]

            # 6. 生成
            r = await cli.post(f"/api/v1/mix/{pid}/render")
            j = await wait_job(cli, r.json()["job_id"], timeout=180)
            assert j["status"] == "success", f"拼接失败: {j.get('error')}"
            r = await cli.get(f"/api/v1/mix/{pid}")
            proj = r.json()
            print(f"[ok] 拼接完成: {proj['clip_count']} 片段, {proj['total_duration']:.1f}s")
            assert proj["status"] == "ready"
            assert Path(proj["output_path"]).exists()

            print("\n[SUCCESS] 阶段3增强功能测试全部通过 ✓")
            print("  ✓ 批量合成 + skip_existing 去重")
            print("  ✓ 高潮检测（自动截取副歌）")
            print("  ✓ 拖拽排序（custom_order 持久化）")
            return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
