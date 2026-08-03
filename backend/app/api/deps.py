"""API 依赖。"""
from __future__ import annotations

from typing import AsyncGenerator

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db_session
from app.models import Template

# FastAPI 依赖：数据库会话
DbSession = get_db_session


async def get_default_template(session: AsyncSession) -> Template | None:
    """取默认模板。"""
    res = await session.execute(
        select(Template).where(Template.is_default == True).limit(1)  # noqa: E712
    )
    return res.scalar_one_or_none()
