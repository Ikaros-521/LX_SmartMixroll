"""SQLAlchemy 声明式基类与公共 mixin。"""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _uuid_str() -> str:
    return uuid.uuid4().hex


def _utcnow() -> dt.datetime:
    return dt.datetime.utcnow()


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
    """创建/更新时间戳。

    用 Python 端默认值（而非 server_default），避免 commit 后
    SQLAlchemy 回读服务端生成值时触发同步 IO（async 上下文不允许）。
    onupdate 也用 Python 端 callable。
    """

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, default=_utcnow, nullable=False
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime, default=_utcnow, onupdate=_utcnow, nullable=False
    )


class PKMixin:
    """hex uuid 主键。单机单库够用，且暴露给前端不泄漏自增序号。"""

    id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=_uuid_str
    )
