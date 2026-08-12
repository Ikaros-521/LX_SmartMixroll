"""音乐源 provider。"""
from app.services.providers.base import (
    DownloadResult,
    MusicProvider,
    SongMeta,
    get_provider,
    list_providers,
    register_provider,
)

# 导入各 provider 模块触发自动注册（netease / kuwo 已可用，其它按需）
from app.services.providers import netease  # noqa: F401
from app.services.providers import kuwo  # noqa: F401

__all__ = [
    "MusicProvider",
    "SongMeta",
    "DownloadResult",
    "register_provider",
    "get_provider",
    "list_providers",
]
