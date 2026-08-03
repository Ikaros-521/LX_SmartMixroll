"""网易云音乐 Provider。

直连网易云公开 API（无需 Node 服务），用 httpx 异步请求。
覆盖：搜索 / 歌曲详情 / 歌词(LRC) / 音频下载。

合规说明：仅用于个人学习与本地使用。下载音频需有合法授权。
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Optional

import httpx

from app.core.logging import get_logger
from app.services.providers.base import (
    DownloadResult,
    MusicProvider,
    SongMeta,
    register_provider,
)

logger = get_logger(__name__)

# 网易云公开接口基址
BASE_URL = "https://music.163.com"
DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Referer": "https://music.163.com",
}
# 请求超时
TIMEOUT = 15.0


class NeteaseProvider:
    """网易云 Provider（纯 httpx，无外部服务依赖）。"""

    name = "netease"

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=BASE_URL,
                headers=DEFAULT_HEADERS,
                timeout=TIMEOUT,
                follow_redirects=True,
            )
        return self._client

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    # ---------- 搜索 ----------
    async def search(self, keyword: str, limit: int = 20) -> list[SongMeta]:
        """搜索歌曲。"""
        cli = await self._get_client()
        try:
            r = await cli.get(
                "/api/search/get",
                params={"s": keyword, "type": 1, "limit": limit, "offset": 0},
            )
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            logger.error("网易云搜索失败: %s", e)
            return []

        if data.get("code") != 200:
            logger.warning("网易云搜索返回异常: code=%s", data.get("code"))
            return []

        songs = data.get("result", {}).get("songs", []) or []
        result: list[SongMeta] = []
        for s in songs:
            artists = s.get("artists") or s.get("ar") or []
            artist_name = artists[0]["name"] if artists else None
            result.append(SongMeta(
                source="netease",
                source_id=str(s["id"]),
                title=s.get("name", ""),
                artist=artist_name,
                album=(s.get("album") or s.get("al") or {}).get("name"),
                duration=(s.get("duration") or 0) / 1000.0 if s.get("duration") else None,
                heat=int(s.get("popularity", 0)),
            ))
        logger.info("网易云搜索 '%s' -> %d 首", keyword, len(result))
        return result

    # ---------- 详情 ----------
    async def get_detail(self, song_id: str) -> Optional[dict]:
        """获取单曲详情（补全元数据）。"""
        cli = await self._get_client()
        try:
            r = await cli.get(
                "/api/song/detail",
                params={"ids": f"[{song_id}]"},
            )
            data = r.json()
            songs = data.get("songs") or []
            return songs[0] if songs else None
        except Exception as e:
            logger.warning("获取详情失败 id=%s: %s", song_id, e)
            return None

    # ---------- 歌词 ----------
    async def get_lyric(self, song_id: str) -> tuple[Optional[str], Optional[str]]:
        """获取歌词。

        返回 (lrc_text, yrc_text)。yrc 为逐字歌词（可能为空）。
        """
        cli = await self._get_client()
        try:
            r = await cli.get(
                "/api/song/lyric",
                params={"id": song_id, "lv": 1, "kv": 1, "tv": -1},
            )
            data = r.json()
        except Exception as e:
            logger.warning("获取歌词失败 id=%s: %s", song_id, e)
            return None, None

        lrc = (data.get("lrc") or {}).get("lyric")
        yrc = (data.get("yrc") or {}).get("lyric")
        return lrc, yrc

    # ---------- 音频 URL ----------
    async def get_audio_url(self, song_id: str) -> Optional[str]:
        """获取音频下载 URL。

        注意：部分歌曲需 VIP/付费，无授权时可能返回 None 或加密链接。
        """
        cli = await self._get_client()
        try:
            r = await cli.get(
                "/api/song/enhance/player/url/v1",
                params={"ids": f"[{song_id}]", "level": "standard", "encodeType": "aac"},
            )
            data = r.json()
        except Exception as e:
            logger.warning("获取音频URL失败 id=%s: %s", song_id, e)
            return None

        if data.get("code") != 200:
            return None
        urls = data.get("data") or []
        if not urls:
            return None
        url = urls[0].get("url")
        if url:
            logger.debug("获取音频URL: id=%s fee=%s size=%s",
                         song_id, urls[0].get("fee"), urls[0].get("size"))
        return url

    # ---------- 下载 ----------
    async def download(self, meta: SongMeta, dest_dir: str) -> DownloadResult:
        """下载音频 + 歌词到本地。"""
        dest = Path(dest_dir)
        dest.mkdir(parents=True, exist_ok=True)
        song_id = meta.source_id

        # 安全文件名
        safe_title = "".join(c for c in meta.title if c not in '<>:"/\\|?*')[:60] or song_id

        # 1. 下载音频
        audio_path: Optional[str] = None
        url = await self.get_audio_url(song_id)
        if url:
            audio_path = str(dest / f"{safe_title}.mp3")
            ok = await self._download_file(url, audio_path)
            if not ok:
                audio_path = None
        if not audio_path:
            return DownloadResult(
                meta=meta, audio_path="", success=False,
                error="无法获取音频URL（可能需要VIP/付费授权，或接口限流）",
            )

        # 2. 下载歌词（失败不影响音频）
        lrc_path: Optional[str] = None
        lrc_format: Optional[str] = None
        lrc_text, yrc_text = await self.get_lyric(song_id)
        lyric_text = yrc_text or lrc_text  # 优先逐字
        if lyric_text:
            lrc_path = str(dest / f"{safe_title}.lrc")
            try:
                Path(lrc_path).write_text(lyric_text, encoding="utf-8")
                lrc_format = "yrc" if yrc_text else "lrc"
            except Exception as e:
                logger.warning("保存歌词失败: %s", e)
                lrc_path = None

        # 3. 补全元数据（搜索结果可能缺字段）
        if not meta.duration or not meta.album:
            detail = await self.get_detail(song_id)
            if detail:
                if not meta.duration and detail.get("duration"):
                    meta.duration = detail["duration"] / 1000.0
                if not meta.album and detail.get("album"):
                    meta.album = detail["album"].get("name")
                if not meta.cover_url and detail.get("album"):
                    meta.cover_url = (detail["album"].get("picUrl")
                                      or detail["album"].get("picStr"))

        logger.info("网易云下载完成: %s - %s (audio=%s, lrc=%s)",
                    meta.title, meta.artist, bool(audio_path), lrc_format)
        return DownloadResult(
            meta=meta,
            audio_path=audio_path,
            lrc_path=lrc_path,
            lrc_format=lrc_format,
            success=True,
        )

    async def _download_file(self, url: str, dest: str) -> bool:
        """流式下载文件。"""
        cli = await self._get_client()
        try:
            # 下载用独立 client（url 是绝对地址，base_url 不影响）
            async with httpx.AsyncClient(
                headers=DEFAULT_HEADERS, timeout=60.0, follow_redirects=True
            ) as dl_cli:
                with open(dest, "wb") as f:
                    async with dl_cli.stream("GET", url) as resp:
                        resp.raise_for_status()
                        async for chunk in resp.aiter_bytes(65536):
                            f.write(chunk)
            # 校验大小
            if os.path.getsize(dest) < 1024:
                logger.warning("下载文件过小，可能无效: %s", dest)
                os.remove(dest)
                return False
            return True
        except Exception as e:
            logger.error("下载失败 %s: %s", url[:60], e)
            if os.path.exists(dest):
                os.remove(dest)
            return False


# 注册单例
_instance = NeteaseProvider()
register_provider("netease", _instance)
