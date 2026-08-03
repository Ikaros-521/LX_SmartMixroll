"""yt-dlp Provider 占位。阶段 1 接入。"""
from __future__ import annotations

from app.services.providers.base import (
    DownloadResult,
    MusicProvider,
    SongMeta,
)


class YtdlpProvider:
    name = "ytdlp"

    async def search(self, keyword: str, limit: int = 20) -> list[SongMeta]:
        raise NotImplementedError("阶段 1 接入 yt-dlp")

    async def download(self, meta: SongMeta, dest_dir: str) -> DownloadResult:
        raise NotImplementedError("阶段 1 接入 yt-dlp")
