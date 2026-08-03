"""Pipeline 模型：可复用的批量流水线配置。

一条流水线把「搜索N首 → 全部合成 → 自动混排 → 输出长视频」串成全自动流程。
config_json 存完整配置（关键词/数量/宽高比/模式/转场等）。
"""
from __future__ import annotations

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, PKMixin, TimestampMixin


class Pipeline(Base, PKMixin, TimestampMixin):
    __tablename__ = "pipelines"

    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str | None] = mapped_column(String(256), nullable=True)

    # 完整配置 JSON：
    # {
    #   "source": "netease",
    #   "keyword": "周杰伦",
    #   "crawl_limit": 5,            # 搜索下载数量
    #   "ratio": "16:9",
    #   "mode": "full",              # full / high_chorus
    #   "render_concurrency": 2,     # 合成并发（可选，默认用全局）
    #   "skip_existing_render": true,# 跳过已有片段
    #   "mix": {
    #     "name": "周杰伦精选",
    #     "sort": "heat_desc",
    #     "transition": "xfade",
    #     "transition_duration": 0.5,
    #     "max_count": null,
    #     "max_total_duration": null
    #   }
    # }
    config_json: Mapped[str] = mapped_column(Text)

    # 最近一次执行信息
    last_run_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    last_run_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
