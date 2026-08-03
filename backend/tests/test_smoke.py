"""冒烟测试：验证 app 能正常创建。"""
import pytest


def test_create_app():
    from app.main import create_app

    app = create_app()
    assert app.title == "LX_SmartMixroll"


@pytest.mark.asyncio
async def test_health(async_client):
    res = await async_client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"
