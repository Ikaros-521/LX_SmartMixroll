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
