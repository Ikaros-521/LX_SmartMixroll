"""Template 模型：视频合成模板。

模板定义了字幕/标题/进度条的位置、字体、配色，以及转场配置。
通过 Jinja2 渲染出 ASS 字幕与 FFmpeg 滤镜参数。
一套模板可同时为 16:9 和 9:16 提供 layout。
"""
from __future__ import annotations

from sqlalchemy import Boolean, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, PKMixin, TimestampMixin


class Template(Base, PKMixin, TimestampMixin):
    __tablename__ = "templates"

    name: Mapped[str] = mapped_column(String(64), unique=True)
    description: Mapped[str | None] = mapped_column(String(256), nullable=True)
    # 支持的宽高比，JSON array: ["16:9","9:16"]
    ratios: Mapped[str] = mapped_column(Text, default='["16:9","9:16"]')

    # layout 配置 JSON：每个宽高比下的标题位置、字幕样式、进度条等
    # 结构示例见 docs/architecture.md
    layout_json: Mapped[str] = mapped_column(Text)

    # ASS 字幕模板（Jinja2），渲染时注入歌词、时长等
    ass_template: Mapped[str] = mapped_column(Text)

    # 转场配置 JSON（混排时片段之间的转场）
    transitions_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    is_default: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
