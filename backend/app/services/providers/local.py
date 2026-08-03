"""本地导入 Provider 占位。"""
from __future__ import annotations

from app.services.providers.base import (
    DownloadResult,
    MusicProvider,
    SongMeta,
    register_provider,
)


class LocalProvider:
    name = "local"

    async def search(self, keyword: str, limit: int = 20) -> list[SongMeta]:
        return []  # 本地不搜索，走 /songs/import-local

    async def download(self, meta: SongMeta, dest_dir: str) -> DownloadResult:
        return DownloadResult(meta=meta, audio_path=meta.source_id or "", success=True)


# register_provider("local", LocalProvider())
