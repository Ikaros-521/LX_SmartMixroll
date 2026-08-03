"""网易云 Provider 占位。阶段 1 接入 NeteaseCloudMusicApi 本地 Node 服务。"""
from __future__ import annotations

from app.core.logging import get_logger
from app.services.providers.base import (
    DownloadResult,
    MusicProvider,
    SongMeta,
    register_provider,
)

logger = get_logger(__name__)


class NeteaseProvider:
    name = "netease"

    async def search(self, keyword: str, limit: int = 20) -> list[SongMeta]:
        # TODO 阶段1: 调 NETEASE_API_BASE/search
        raise NotImplementedError("阶段 1 接入 NeteaseCloudMusicApi")

    async def download(self, meta: SongMeta, dest_dir: str) -> DownloadResult:
        # TODO 阶段1: song/url + lyric 接口
        raise NotImplementedError("阶段 1 接入 NeteaseCloudMusicApi")


# 自动注册（阶段1实现后取消注释）
# register_provider("netease", NeteaseProvider())
