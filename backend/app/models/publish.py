"""视频发布相关模型：账号登录态 + 发布任务记录。

从 LX_SmartClip 的 publish_accounts / publish_tasks 表移植，改为当前项目的
SQLAlchemy ORM 风格（Base + PKMixin + TimestampMixin）。靠 Base.metadata.create_all
自动建表，无需 Alembic migration。
"""
from __future__ import annotations

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, PKMixin, TimestampMixin


class PublishAccount(Base, PKMixin, TimestampMixin):
    """某平台某账号的登录态记录。

    platform + account 是业务唯一键（cookie 文件也按此命名）。
    cookie 实体（storage_state.json）不在 DB，落在 data/cookies/<platform>/<account>.json。
    """
    __tablename__ = "publish_accounts"

    platform: Mapped[str] = mapped_column(String(32), index=True)        # bilibili / douyin ...
    account: Mapped[str] = mapped_column(String(64), default="main", index=True)
    # 用户自定义显示名（多账号矩阵区分"谁是谁"）
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # logged_in | expired
    login_status: Mapped[str] = mapped_column(String(16), default="logged_in")
    last_login_at: Mapped[str | None] = mapped_column(DateTime, nullable=True)
    last_used_at: Mapped[str | None] = mapped_column(DateTime, nullable=True)
    # 最近一次错误（登录/发布失败原因）
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class PublishTask(Base, PKMixin, TimestampMixin):
    """一次发布任务记录（含进度/结果/日志）。

    一个任务可对单视频多平台发布；当前业务上一次只发一个平台（bilibili）。
    进度通过 worker 子进程 stdout 协议回传，存 progress_json + log。
    """
    __tablename__ = "publish_tasks"

    # 视频文件绝对路径
    video_path: Mapped[str] = mapped_column(String(512))
    video_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    # 视频来源的混排项目（可选，用于反查）
    mix_project_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)

    # 发布项 JSON 数组（PublishItem.to_dict() 列表）
    items_json: Mapped[str] = mapped_column(Text)

    # pending / running / succeeded / failed / partial / cancelled
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)

    # 最近一次进度（PROGRESS 行的 payload）
    progress_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 最终结果（result.json 内容）
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 累积日志（worker stdout 非 PROGRESS 行 + 关键步骤）
    log: Mapped[str] = mapped_column(Text, default="")
    # 完成进度百分比（0-100），冗余字段便于前端展示
    progress_pct: Mapped[int] = mapped_column(Integer, default=0)
