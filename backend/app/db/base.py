"""SQLAlchemy 声明式基类与公共 mixin。"""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _uuid_str() -> str:
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    """所有模型的基类。"""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for col in self.__table__.columns:
            val = getattr(self, col.name)
            if isinstance(val, dt.datetime):
                val = val.isoformat()
            out[col.name] = val
        return out


class TimestampMixin:
    """创建/更新时间戳。"""

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )


class PKMixin:
    """hex uuid 主键。单机单库够用，且暴露给前端不泄漏自增序号。"""

    id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=_uuid_str
    )
