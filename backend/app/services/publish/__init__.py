"""发布素材生成服务。

包含：
- info_generator：用 LLM 生成视频发布信息（标题/简介/标签）
- cover_builder：用 ffmpeg 截图 + Pillow 拼图生成封面（横屏 B站 / 竖屏 抖音）

产物落盘到 data/outputs/covers/，路径写回 MixProject。
"""
from app.services.publish.cover_builder import CoverResult, generate_covers
from app.services.publish.info_generator import PublishInfo, generate_publish_info

__all__ = [
    "generate_publish_info",
    "PublishInfo",
    "generate_covers",
    "CoverResult",
]
