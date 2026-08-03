"""Wallpaper 模型：动态壁纸视频（用作合成背景）。"""
from __future__ import annotations

from sqlalchemy import Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, PKMixin, TimestampMixin


class Wallpaper(Base, PKMixin, TimestampMixin):
    __tablename__ = "wallpapers"

    source: Mapped[str] = mapped_column(String(32), index=True)  # pexels/pixabay/local
    source_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)

    # 远程信息
    url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    cover_url: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # 本地信息
    local_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)  # 秒
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # 分类
    theme: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    tags: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON array string

    # 状态: pending / ready / error
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
