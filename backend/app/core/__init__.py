"""核心模块：配置、日志、依赖注入。"""
from app.core.config import settings, media_subdir
from app.core.logging import get_logger, setup_logging

__all__ = ["settings", "media_subdir", "get_logger", "setup_logging"]
