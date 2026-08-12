"""应用全局设置（单行表）。

存放可在前端「设置」页修改、需持久化且运行时生效的参数：
- 视频合成：码率 / 预设 / 帧率
- 视频发布：无头模式 / 各阶段超时

设计为单行表：主键固定为 GLOBAL_SETTINGS_ID，确保全应用只有一份配置。
启动时 settings_store.ensure_settings_row() 会写入种子行（用 config.py 默认值）。
每次读取后，settings_store 会把字段值回写到 app.core.config.settings 单例，
使所有读 settings.XXX 的代码（合成 ffmpeg 参数、preset 等）即时拿到最新值。

靠 Base.metadata.create_all 自动建表；新增列由 db/session._ensure_columns 兜底。
"""
from __future__ import annotations

from sqlalchemy import Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, PKMixin, TimestampMixin

# 固定主键：单行设置表，确保全局唯一一份配置
GLOBAL_SETTINGS_ID = "global"


class AppSetting(Base, PKMixin, TimestampMixin):
    """应用全局设置（单行）。

    主键恒为 "global"。所有可配置项以独立列存放，便于类型校验与查询。
    """

    __tablename__ = "app_settings"

    # ---- 视频合成 ----
    video_bitrate: Mapped[str] = mapped_column(String(16), default="4500k")
    # libx264 预设（ultrafast..veryslow）；NVENC 用数字预设（探测时自动转换）
    video_preset: Mapped[str] = mapped_column(String(16), default="medium")
    video_fps: Mapped[int] = mapped_column(Integer, default=30)

    # ---- 视频发布 ----
    publish_headless: Mapped[bool] = mapped_column(Boolean, default=True)
    publish_timeout_goto: Mapped[int] = mapped_column(Integer, default=90)
    publish_timeout_login_scan: Mapped[int] = mapped_column(Integer, default=300)
    publish_timeout_upload: Mapped[int] = mapped_column(Integer, default=900)
    publish_timeout_publish_btn: Mapped[int] = mapped_column(Integer, default=300)
    publish_timeout_selector: Mapped[int] = mapped_column(Integer, default=10)
