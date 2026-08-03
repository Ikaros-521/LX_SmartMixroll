"""音乐源 provider。"""
from app.services.providers.base import (
    DownloadResult,
    MusicProvider,
    SongMeta,
    get_provider,
    list_providers,
    register_provider,
)

__all__ = [
    "MusicProvider",
    "SongMeta",
    "DownloadResult",
    "register_provider",
    "get_provider",
    "list_providers",
]
