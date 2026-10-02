"""MixProject / MixItem 模型：混排项目与项目内片段。"""
from __future__ import annotations

from sqlalchemy import Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, PKMixin, TimestampMixin


class MixProject(Base, PKMixin, TimestampMixin):
    __tablename__ = "mix_projects"

    name: Mapped[str] = mapped_column(String(128))
    ratio: Mapped[str] = mapped_column(String(8), default="16:9")  # 输出宽高比

    # 混排规则 JSON：筛选条件 + 排序规则 + 数量/总时长上限
    # 结构见 docs/architecture.md
    rule_json: Mapped[str] = mapped_column(Text)

    # 输出
    output_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    total_duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    clip_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # 状态: draft / queued / rendering / ready / error
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    error: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    # ---- 发布信息（一键生成，供 B站/抖音发布使用）----
    # 标题/简介/标签由 LLM 生成；可手动编辑覆盖
    publish_title: Mapped[str | None] = mapped_column(String(256), nullable=True)
    publish_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 标签 JSON 数组：["华语","周杰伦","热门"]
    publish_tags_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 封面图（由视频截图拼图生成）
    cover_landscape_path: Mapped[str | None] = mapped_column(String(512), nullable=True)  # 横屏(B站)
    cover_portrait_path: Mapped[str | None] = mapped_column(String(512), nullable=True)   # 竖屏(抖音)
    cover_ratio_4_3_path: Mapped[str | None] = mapped_column(String(512), nullable=True)  # 4:3(B站首页)
    # 封面每格文字模式: title_artist(歌名+歌手, 默认) / title(仅歌名)
    cover_label_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)

    items = relationship(
        "MixItem", back_populates="project", cascade="all, delete-orphan",
        order_by="MixItem.order", lazy="selectin",
    )


class MixItem(Base, PKMixin, TimestampMixin):
    __tablename__ = "mix_items"

    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("mix_projects.id", ondelete="CASCADE"), index=True
    )
    clip_id: Mapped[str] = mapped_column(String(32), ForeignKey("clips.id"), index=True)
    order: Mapped[int] = mapped_column(Integer, default=0, index=True)
    # 与上一片段的转场名（可选）：xfade/fade/none
    transition: Mapped[str | None] = mapped_column(String(32), nullable=True)
    note: Mapped[str | None] = mapped_column(String(256), nullable=True)

    project = relationship("MixProject", back_populates="items")
    clip = relationship("Clip", lazy="selectin")
