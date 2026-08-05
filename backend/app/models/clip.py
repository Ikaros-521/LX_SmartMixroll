"""Clip 模型：单首音乐合成出来的成品视频片段。"""
from __future__ import annotations

from sqlalchemy import Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, PKMixin, TimestampMixin


class Clip(Base, PKMixin, TimestampMixin):
    __tablename__ = "clips"
    # 同一首歌 + 同一尺寸 + 同一播放模式 全局唯一：
    # 重新合成前必须删除旧视频，保证 AI 导演检测到的就是最终产物。
    __table_args__ = (
        UniqueConstraint(
            "song_id", "ratio", "mode",
            name="uq_clips_song_ratio_mode",
        ),
    )

    song_id: Mapped[str] = mapped_column(String(32), ForeignKey("songs.id"), index=True)
    wallpaper_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("wallpapers.id"), nullable=True, index=True
    )
    template_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("templates.id"), index=True
    )

    ratio: Mapped[str] = mapped_column(String(8), index=True)  # "16:9" / "9:16"
    # full: 完整播放；high_chorus: 截取高潮
    mode: Mapped[str] = mapped_column(String(16), default="full")

    path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    thumbnail_path: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # 状态: pending / rendering / ready / error
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    error: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    song = relationship("Song", lazy="selectin")
