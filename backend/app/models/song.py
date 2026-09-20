"""Song 模型：一首音乐。"""
from __future__ import annotations

from sqlalchemy import Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, PKMixin, TimestampMixin


class Song(Base, PKMixin, TimestampMixin):
    __tablename__ = "songs"

    # 来源标识
    source: Mapped[str] = mapped_column(String(32), index=True)  # netease/local/ytdlp
    source_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)

    # 元数据
    title: Mapped[str] = mapped_column(String(256))
    artist: Mapped[str | None] = mapped_column(String(256), nullable=True, index=True)
    album: Mapped[str | None] = mapped_column(String(256), nullable=True)
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)  # 秒
    cover_url: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # 分类字段（用于混排筛选/排序）
    style: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)   # 流派: pop/rock...
    theme: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)   # 主题: 励志/伤感...
    heat: Mapped[int] = mapped_column(Integer, default=0, index=True)                  # 热度，越大越热
    tags: Mapped[str | None] = mapped_column(Text, nullable=True)                      # JSON array string

    # 本地资源
    audio_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    lrc_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    lrc_format: Mapped[str | None] = mapped_column(String(16), nullable=True)  # lrc / yrc / null

    # 状态: pending(元数据) / ready(已下载音频+歌词) / error / imported(本地视频导入的伴生记录，随片段删除)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
