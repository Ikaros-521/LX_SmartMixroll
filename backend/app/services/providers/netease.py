"""网易云音乐 Provider。

直连网易云公开 API（无需 Node 服务），用 httpx 异步请求。
覆盖：搜索 / 歌曲详情 / 歌词(LRC) / 音频下载 / 账号登录。

合规说明：仅用于个人学习与本地使用。下载音频需有合法授权。
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Optional

import httpx

from app.core.config import settings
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

# 音频质量等级（网易云 level 参数），从高到低：
#   hires=Hi-Res / lossless=FLAC无损 / exhigh=320k / higher=192k / standard=128k
# 请求等级拿不到（如无损需 VIP）时，按此顺序逐级回退
_LEVEL_LADDER = ["hires", "lossless", "exhigh", "higher", "standard"]


class NeteaseProvider:
    """网易云 Provider（纯 httpx，无外部服务依赖）。

    支持 Cookie 持久化：登录后自动保存到文件，重启后自动加载。
    登录后可以获取 VIP 歌曲的音频 URL。
    """

    name = "netease"

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None
        self._cookies: dict[str, str] = {}
        self._login_info: Optional[dict] = None  # 登录用户信息
        self._load_cookies()

    # ---------- Cookie 持久化 ----------
    @property
    def is_logged_in(self) -> bool:
        """是否已登录（有有效 Cookie）。"""
        return bool(self._cookies.get("MUSIC_U"))

    @property
    def login_info(self) -> Optional[dict]:
        """已登录用户的昵称等信息。"""
        return self._login_info

    def _cookie_file(self) -> Path:
        return settings.netease_cookie_file

    def _load_cookies(self) -> None:
        """从文件加载 Cookie。"""
        cf = self._cookie_file()
        if cf.exists():
            try:
                data = json.loads(cf.read_text(encoding="utf-8"))
                self._cookies = data.get("cookies", {})
                self._login_info = data.get("login_info")
                if self._cookies.get("MUSIC_U"):
                    logger.info("网易云 Cookie 已加载 (uid=%s)",
                                self._login_info.get("userId") if self._login_info else "?")
            except Exception as e:
                logger.warning("加载网易云 Cookie 失败: %s", e)
                self._cookies = {}
                self._login_info = None

    def _save_cookies(self) -> None:
        """保存 Cookie 到文件。"""
        cf = self._cookie_file()
        cf.parent.mkdir(parents=True, exist_ok=True)
        try:
            cf.write_text(
                json.dumps({
                    "cookies": self._cookies,
                    "login_info": self._login_info,
                }, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            logger.info("网易云 Cookie 已保存")
        except Exception as e:
            logger.warning("保存网易云 Cookie 失败: %s", e)

    # ---------- 登录 / 登出 ----------
    async def login(self, phone: str, password: str) -> dict:
        """手机号 + 密码登录。

        返回 {"ok": true, "nickname": "..."} 或 {"ok": false, "error": "..."}
        """
        # MD5 密码（网易云要求）
        md5_pw = hashlib.md5(password.encode()).hexdigest()

        cli = await self._get_client()
        try:
            r = await cli.post(
                "/api/login/cellphone",
                data={"phone": phone, "password": md5_pw, "rememberLogin": "true"},
            )
            data = r.json()
        except Exception as e:
            logger.error("登录请求失败: %s", e)
            return {"ok": False, "error": f"登录请求失败: {e}"}

        code = data.get("code")
        if code == 200:
            # 提取 Cookie
            self._extract_cookies_from_response(r)
            # 提取用户信息
            profile = data.get("profile") or {}
            account = data.get("account") or {}
            self._login_info = {
                "userId": account.get("id") or profile.get("userId"),
                "nickname": profile.get("nickname", phone),
                "vipType": profile.get("vipType", 0),
            }
            self._save_cookies()
            # 重建 client 以应用新 cookie
            await self._reset_client()
            logger.info("网易云登录成功: %s (vipType=%s)",
                        self._login_info.get("nickname"), self._login_info.get("vipType"))
            return {"ok": True, "nickname": self._login_info.get("nickname")}
        elif code == 501:
            return {"ok": False, "error": "账号不存在，请检查手机号"}
        elif code == 502:
            return {"ok": False, "error": "密码错误"}
        elif code == 503:
            return {"ok": False, "error": "需要验证码，请在浏览器中登录 music.163.com 后手动粘贴 Cookie"}
        else:
            msg = data.get("message") or data.get("msg") or f"错误码: {code}"
            return {"ok": False, "error": f"登录失败: {msg}"}

    async def login_with_cookie(self, cookie_str: str) -> dict:
        """直接使用 Cookie 字符串登录（从浏览器复制）。

        cookie_str 格式: "MUSIC_U=xxx; __csrf=xxx; ..."
        返回 {"ok": true, "nickname": "..."}
        """
        # 解析 cookie 字符串
        new_cookies: dict[str, str] = {}
        for part in cookie_str.split(";"):
            part = part.strip()
            if "=" in part:
                k, v = part.split("=", 1)
                new_cookies[k.strip()] = v.strip()

        if not new_cookies.get("MUSIC_U"):
            return {"ok": False, "error": "Cookie 中未找到 MUSIC_U，请确认已登录 music.163.com"}

        self._cookies = new_cookies
        await self._reset_client()

        # 用 Cookie 获取用户信息来验证
        try:
            info = await self._get_login_status()
            if info:
                self._login_info = info
                self._save_cookies()
                logger.info("网易云 Cookie 登录成功: %s", info.get("nickname"))
                return {"ok": True, "nickname": info.get("nickname", "未知")}
            else:
                self._cookies = {}
                self._login_info = None
                return {"ok": False, "error": "Cookie 无效或已过期，请重新获取"}
        except Exception as e:
            self._cookies = {}
            self._login_info = None
            return {"ok": False, "error": f"Cookie 验证失败: {e}"}

    async def logout(self) -> None:
        """登出，清除 Cookie。"""
        self._cookies = {}
        self._login_info = None
        cf = self._cookie_file()
        if cf.exists():
            try:
                cf.unlink()
            except Exception:
                pass
        await self._reset_client()
        logger.info("网易云已登出")

    async def _get_login_status(self) -> Optional[dict]:
        """通过 /api/nuser/account/get 获取登录状态。"""
        cli = await self._get_client()
        try:
            r = await cli.get("/api/nuser/account/get")
            data = r.json()
            if data.get("code") == 200:
                profile = data.get("profile") or {}
                account = data.get("account") or {}
                return {
                    "userId": account.get("id") or profile.get("userId"),
                    "nickname": profile.get("nickname", "?"),
                    "vipType": profile.get("vipType", 0),
                }
        except Exception as e:
            logger.warning("获取登录状态失败: %s", e)
        return None

    def _extract_cookies_from_response(self, resp: httpx.Response) -> None:
        """从响应头提取 Set-Cookie。"""
        for cookie in resp.cookies.jar:
            self._cookies[cookie.name] = cookie.value

    # ---------- HTTP Client ----------
    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=BASE_URL,
                headers=DEFAULT_HEADERS,
                cookies=self._cookies,
                timeout=TIMEOUT,
                follow_redirects=True,
            )
        return self._client

    async def _reset_client(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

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
            # 有些歌曲在搜索结果里直接带了试听片段 URL（30s 免费片段）
            preview_url = s.get("mp3Url") or None
            meta = SongMeta(
                source="netease",
                source_id=str(s["id"]),
                title=s.get("name", ""),
                artist=artist_name,
                album=(s.get("album") or s.get("al") or {}).get("name"),
                duration=(s.get("duration") or 0) / 1000.0 if s.get("duration") else None,
                heat=int(s.get("popularity", 0)),
            )
            # 如果搜索结果自带试听 URL，存到 tags 里以便前端使用
            if preview_url:
                meta.tags = [f"preview_url:{preview_url}"]
            result.append(meta)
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
        """获取音频试听/下载 URL。

        策略：
        1. 已登录时按 NETEASE_AUDIO_LEVEL 配置的等级请求（拿不到自动逐级回退）
        2. 都拿不到时退回公开直链（免费歌曲 128kbps，无需登录）

        直链格式：https://music.163.com/song/media/outer/url?id={id}.mp3
        """
        info = await self._get_audio_url_best(song_id)
        return info[0] if info else None

    def _level_chain(self) -> list[str]:
        """从配置等级开始的逐级回退序列。"""
        want = settings.NETEASE_AUDIO_LEVEL
        if want in _LEVEL_LADDER:
            return _LEVEL_LADDER[_LEVEL_LADDER.index(want):]
        logger.warning("无效的 NETEASE_AUDIO_LEVEL=%s，回退到 exhigh", want)
        return _LEVEL_LADDER[2:]

    async def _get_audio_url_best(self, song_id: str) -> Optional[tuple[str, str]]:
        """按配置等级（含逐级回退）获取音频。

        返回 (url, ext)，ext 为实际音频格式（mp3/flac），用于落盘扩展名。
        """
        if self.is_logged_in:
            for level in self._level_chain():
                info = await self._get_audio_url_api(song_id, level)
                if info:
                    ext = info.get("type") or "mp3"
                    logger.info("获取音频: id=%s level=%s br=%s type=%s",
                                song_id, level, info.get("br"), ext)
                    return info["url"], ext
        # 公开直链：免费歌曲都可以直接播放（128kbps，无需登录）
        logger.debug("使用公开直链: id=%s", song_id)
        return f"https://music.163.com/song/media/outer/url?id={song_id}.mp3", "mp3"

    async def _get_audio_url_api(self, song_id: str, level: str) -> Optional[dict]:
        """通过 API 获取指定等级的音频 URL（需登录，支持 VIP 歌曲）。

        返回接口 data 中的首项（含 url/type/br/fee），无可用 URL 时返回 None。
        """
        cli = await self._get_client()
        encode_type = "flac" if level in ("lossless", "hires") else "mp3"
        try:
            r = await cli.get(
                "/api/song/enhance/player/url/v1",
                params={"ids": f"[{song_id}]", "level": level, "encodeType": encode_type},
            )
            data = r.json()
        except Exception as e:
            logger.warning("API获取音频URL失败 id=%s level=%s: %s", song_id, level, e)
            return None

        if data.get("code") != 200:
            return None
        urls = data.get("data") or []
        if not urls:
            return None
        item = urls[0]
        # url 为空 = 该等级无权限/无资源（如无损需 VIP），交给上层降级
        if not item.get("url"):
            logger.debug("等级 %s 无可用URL: id=%s fee=%s", level, song_id, item.get("fee"))
            return None
        return item

    # ---------- 下载 ----------
    async def download(self, meta: SongMeta, dest_dir: str) -> DownloadResult:
        """下载音频 + 歌词到本地。"""
        dest = Path(dest_dir)
        dest.mkdir(parents=True, exist_ok=True)
        song_id = meta.source_id

        # 安全文件名
        safe_title = "".join(c for c in meta.title if c not in '<>:"/\\|?*')[:60] or song_id

        # 1. 下载音频（ext 为实际格式：mp3 / flac 无损）
        audio_path: Optional[str] = None
        resolved = await self._get_audio_url_best(song_id)
        if resolved:
            url, ext = resolved
            audio_path = str(dest / f"{safe_title}.{ext}")
            ok = await self._download_file(url, audio_path)
            if not ok:
                audio_path = None
        if not audio_path:
            hint = ""
            if not self.is_logged_in:
                hint = "（提示：登录网易云账号后可下载 VIP 歌曲）"
            return DownloadResult(
                meta=meta, audio_path="", success=False,
                error=f"无法获取音频URL（可能需要VIP/付费授权，或接口限流）{hint}",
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
