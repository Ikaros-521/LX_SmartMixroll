"""后端集成测试：导入歌曲+歌词 → 触发合成 → 验证产物。

启动后端 → 通过真实 HTTP API 完成全链路 → 检查 Clip 状态与产物文件。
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
DATA = BACKEND / "data" / "_pipeline_test"


async def prepare_test_assets() -> tuple[str, str]:
    """生成测试音频 + LRC。"""
    from app.tasks.ffmpeg import run_ffmpeg
    DATA.mkdir(parents=True, exist_ok=True)
    audio = DATA / "demo.mp3"
    lrc = DATA / "demo.lrc"

    if not audio.exists():
        res = await run_ffmpeg(
            ["-f", "lavfi", "-i", "sine=frequency=330:duration=10",
             "-af", "volume=0.3", "-c:a", "libmp3lame", "-b:a", "128k",
             "-t", "10", str(audio)],
            total_duration=10, label="gen_mp3",
        )
        assert res.success

    lrc.write_text(
        "[ti:Demo Song]\n[ar:Test Artist]\n"
        "[00:01.00]Welcome to LX SmartMixroll\n"
        "[00:03.50]This is a render pipeline test\n"
        "[00:06.00]字幕烧录与背景循环\n"
        "[00:08.00]最后一行歌词\n",
        encoding="utf-8",
    )
    return str(audio), str(lrc)


async def main() -> int:
    # 清干净 db
    db = BACKEND / "data" / "app.db"
    if db.exists():
        db.unlink()

    proc = subprocess.Popen(
        [str(VENV_PY), "-m", "uvicorn", "app.main:app",
         "--host", "127.0.0.1", "--port", "8000", "--log-level", "warning"],
        cwd=str(BACKEND),
    )
    try:
        async with httpx.AsyncClient(base_url=BASE, timeout=60) as cli:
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

            # 准备素材
            sys.path.insert(0, str(BACKEND))
            audio, lrc = await prepare_test_assets()
            print(f"[ok] 测试素材: {Path(audio).name}, {Path(lrc).name}")

            # 1. 导入歌曲（带歌词）
            r = await cli.post("/api/v1/songs/import-local", json={
                "file_path": audio, "lrc_path": lrc,
                "title": "Pipeline Demo", "artist": "Test",
                "copy": True,
            })
            assert r.status_code == 200, r.text
            song = r.json()
            song_id = song["id"]
            print(f"[ok] 导入歌曲: {song['title']} id={song_id[:8]}.. dur={song['duration']:.1f}s lrc={'有' if song['lrc_path'] else '无'}")
            assert song["lrc_path"], "歌词未关联"
            assert song["status"] == "ready"
            assert song["duration"] and song["duration"] > 5

            # 2. 触发合成（16:9）
            r = await cli.post("/api/v1/clips/render", json={
                "song_id": song_id, "ratio": "16:9", "mode": "full",
            })
            assert r.status_code == 200, r.text
            job_id = r.json()["job_id"]
            clip_id = r.json()["clip_id"]
            print(f"[ok] 提交合成: job={job_id[:8]}.. clip={clip_id[:8]}..")

            # 3. 轮询任务
            for _ in range(120):
                r = await cli.get(f"/api/v1/jobs/{job_id}")
                j = r.json()
                if j["status"] in ("success", "failed"):
                    break
                await asyncio.sleep(1)
            print(f"[ok] 任务结束: status={j['status']} progress={j['progress']}")
            assert j["status"] == "success", f"任务失败: {j.get('error')}"

            # 4. 查 Clip 详情
            r = await cli.get(f"/api/v1/clips/{clip_id}")
            clip = r.json()
            print(f"[ok] Clip: status={clip['status']} dur={clip['duration']:.1f}s "
                  f"{clip['width']}x{clip['height']} thumb={'有' if clip['thumbnail_path'] else '无'}")
            assert clip["status"] == "ready"
            assert clip["path"] and Path(clip["path"]).exists(), f"产物文件不存在: {clip['path']}"
            assert clip["width"] == 1920 and clip["height"] == 1080

            # 5. 验证媒体服务能取到文件
            import urllib.parse
            media_url = "/api/v1/media/file?path=" + urllib.parse.quote(clip["path"], safe="")
            r = await cli.get(media_url)
            print(f"[ok] 媒体服务: {r.status_code} content-type={r.headers.get('content-type')} size={len(r.content)}B")
            assert r.status_code == 200

            print("\n[SUCCESS] 后端合成管线集成测试全部通过 ✓")
            print(f"  产物: {clip['path']}")
            print(f"  缩略图: {clip['thumbnail_path']}")
            return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
