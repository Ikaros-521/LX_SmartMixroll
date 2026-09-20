"""Clips API 测试：批量合成的模板参数校验。"""
import pytest


@pytest.mark.asyncio
async def test_render_batch_requires_songs(async_client):
    res = await async_client.post(
        "/api/v1/clips/render-batch", json={"song_ids": []}
    )
    assert res.status_code == 400


@pytest.mark.asyncio
async def test_render_batch_unknown_template(async_client):
    """指定不存在的模板应返回 404，而不是静默回退默认模板。"""
    res = await async_client.post(
        "/api/v1/clips/render-batch",
        json={"song_ids": ["some-song"], "template_id": "no-such-template"},
    )
    assert res.status_code == 404
    assert "模板不存在" in res.json()["detail"]


@pytest.mark.asyncio
async def test_render_batch_template_id_overrides_default(async_client):
    """有效 template_id 应通过校验并用于任务（用无效歌曲验证后续流程不崩）。"""
    import json
    from sqlalchemy import select
    from app.db import db_session
    from app.main import _ensure_default_template, _ensure_jp_template
    from app.models import Template

    # 种子模板（幂等）
    await _ensure_default_template()
    await _ensure_jp_template()
    async with db_session() as s:
        jp = (
            await s.execute(select(Template).where(Template.name == "日语模板"))
        ).scalar_one_or_none()
    assert jp is not None
    layout = json.loads(jp.layout_json)
    assert layout["font"]["family"] == "Noto Serif JP"

    # 无效歌曲 + 有效模板 → 走到歌曲校验分支（skipped），模板校验已通过
    res = await async_client.post(
        "/api/v1/clips/render-batch",
        json={"song_ids": ["no-such-song"], "template_id": jp.id},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["created"] == []
    assert body["skipped"][0]["reason"] == "歌曲不存在"


# ──────────────────────────────────────────────
# 本地视频导入
# ──────────────────────────────────────────────

def _make_test_video(path, size: str = "320x240", duration: float = 2.0) -> None:
    """用 ffmpeg lavfi 生成一个带音频的测试视频。"""
    import subprocess

    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", f"testsrc=duration={duration}:size={size}:rate=15",
            "-f", "lavfi", "-i", f"sine=duration={duration}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(path),
        ],
        check=True,
    )


async def _cleanup_clips(async_client, clip_ids: list[str]) -> None:
    """测试后清理导入的片段（同时验证删除会清理复制文件与计数正确）。"""
    if clip_ids:
        res = await async_client.post("/api/v1/clips/batch-delete", json={"ids": clip_ids})
        assert res.status_code == 200
        assert f"已删除 {len(clip_ids)}" in res.json()["message"]


@pytest.mark.asyncio
async def test_import_upload_local_video(async_client, tmp_path):
    """上传导入：登记 Song(import) + Clip(ready)，自动识别横屏宽高比与时长。"""
    from app.main import _ensure_default_template

    await _ensure_default_template()

    video = tmp_path / "my_test_clip.mp4"
    _make_test_video(video, size="320x240")

    with open(video, "rb") as f:
        res = await async_client.post(
            "/api/v1/clips/import-upload",
            files=[("files", ("my_test_clip.mp4", f, "video/mp4"))],
            data={"artist": "测试署名"},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 1
    assert body["skipped"] == []

    clip = body["created"][0]
    clip_ids = [clip["id"]]
    try:
        assert clip["status"] == "ready"
        assert clip["ratio"] == "16:9"  # 320x240 横屏 → 16:9
        assert clip["duration"] is not None and clip["duration"] > 1
        assert clip["song"]["title"] == "my_test_clip"
        assert clip["song"]["artist"] == "测试署名"
        assert clip["path"] and "clips" in clip["path"]
        # 缩略图已生成
        assert clip["thumbnail_path"]

        # 出现在片段列表且可按关键词搜到
        res = await async_client.get(
            "/api/v1/clips", params={"keyword": "my_test_clip"}
        )
        assert res.status_code == 200
        assert any(c["id"] == clip["id"] for c in res.json()["items"])
    finally:
        await _cleanup_clips(async_client, clip_ids)


@pytest.mark.asyncio
async def test_import_upload_portrait_ratio_and_invalid_ext(async_client, tmp_path):
    """竖屏视频归类 9:16；非法扩展名跳过并给出原因。"""
    from app.main import _ensure_default_template

    await _ensure_default_template()

    portrait = tmp_path / "portrait_clip.mp4"
    _make_test_video(portrait, size="240x320")

    bad = tmp_path / "notes.txt"
    bad.write_text("not a video", encoding="utf-8")

    with open(portrait, "rb") as fp, open(bad, "rb") as fb:
        res = await async_client.post(
            "/api/v1/clips/import-upload",
            files=[
                ("files", ("portrait_clip.mp4", fp, "video/mp4")),
                ("files", ("notes.txt", fb, "text/plain")),
            ],
        )
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 1
    assert len(body["skipped"]) == 1
    assert "不支持的格式" in body["skipped"][0]["reason"]

    clip = body["created"][0]
    try:
        assert clip["ratio"] == "9:16"
    finally:
        await _cleanup_clips(async_client, [clip["id"]])


@pytest.mark.asyncio
async def test_import_local_paths(async_client, tmp_path):
    """路径导入：服务端文件复制进 data/clips，缺失路径跳过。"""
    from app.main import _ensure_default_template

    await _ensure_default_template()

    video = tmp_path / "path_import_clip.mp4"
    _make_test_video(video)

    res = await async_client.post(
        "/api/v1/clips/import-local",
        json={
            "file_paths": [str(video), "Z:/no/such/file.mp4"],
            "artist": "路径导入",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 1
    assert body["skipped"][0]["reason"] == "文件不存在"

    clip = body["created"][0]
    clip_ids = [clip["id"]]
    try:
        from pathlib import Path

        imported = Path(clip["path"])
        assert imported.is_file()
        assert imported.name == "path_import_clip.mp4"

        # 伴生歌曲状态为 imported（不进入可渲染曲库）
        song_id = clip["song"]["id"]
        res = await async_client.get(f"/api/v1/songs/{song_id}")
        assert res.status_code == 200
        assert res.json()["status"] == "imported"

        # 删除片段后副本文件与伴生歌曲一并清理
        await _cleanup_clips(async_client, clip_ids)
        clip_ids = []
        assert not imported.exists()
        res = await async_client.get(f"/api/v1/songs/{song_id}")
        assert res.status_code == 404
    finally:
        await _cleanup_clips(async_client, clip_ids)
