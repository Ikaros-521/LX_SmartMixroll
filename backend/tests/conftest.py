"""pytest 配置与 fixtures。"""
import asyncio
import os
import sys
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# 让 backend/ 在 sys.path
BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

# 测试用临时 SQLite
os.environ["DATABASE_PATH"] = "data/test.db"
os.environ["MEDIA_ROOT"] = "data"


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="session")
async def app_instance():
    from app.main import create_app

    app = create_app()
    # 不跑 lifespan（避免影响测试 DB），手动初始化
    from app.db import init_db, close_db
    await init_db()
    yield app
    await close_db()


@pytest_asyncio.fixture
async def async_client(app_instance):
    transport = ASGITransport(app=app_instance)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
