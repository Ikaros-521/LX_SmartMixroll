"""应用配置。

所有可调参数集中在此。优先读环境变量，便于启动脚本或 .env 覆盖。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/ 根目录（本文件在 backend/app/core/ 下，往上两级）
BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
# 项目根目录（monorepo 根）
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    """全局配置。可通过 .env 文件或环境变量覆盖。"""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---- 基础 ----
    APP_NAME: str = "LX_SmartMixroll"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"
    # 前端开发服务器地址，用于 CORS
    FRONTEND_ORIGIN: str = "http://localhost:5173"

    # ---- 数据库 ----
    # SQLite 文件路径，相对 backend/ 解析
    DATABASE_PATH: str = "data/app.db"

    # ---- 媒体存储 ----
    # 媒体根目录，相对 backend/ 解析；可改成绝对路径指向 F 盘大目录
    MEDIA_ROOT: str = "data"

    # ---- FFmpeg ----
    FFMPEG_BIN: str = "ffmpeg"
    FFPROBE_BIN: str = "ffprobe"

    # ---- 任务并发 ----
    # 同时运行的合成/拼接任务上限，防止 CPU 打满
    MAX_RENDER_CONCURRENCY: int = 2
    # 同时运行的爬取任务上限
    MAX_CRAWL_CONCURRENCY: int = 3

    # ---- 音乐源 ----
    # NeteaseCloudMusicApi 本地 Node 服务地址
    NETEASE_API_BASE: str = "http://localhost:3000"
    NETEASE_API_ENABLED: bool = True
    # 网易云 Cookie 持久化路径（登录后自动保存，重启后自动加载）
    NETEASE_COOKIE_PATH: str = "data/netease_cookie.json"
    # 网易云音频质量等级（登录后生效，拿不到时自动逐级回退）：
    #   standard=128k / higher=192k / exhigh=320k / lossless=FLAC无损 / hires=Hi-Res
    # 无损及以上需要 VIP 账号；默认 320k 为非 VIP 可拿到的最高音质
    NETEASE_AUDIO_LEVEL: str = "exhigh"
    # yt-dlp 兜底
    YTDLP_ENABLED: bool = True
    # 本地导入始终可用
    LOCAL_IMPORT_ENABLED: bool = True

    # ---- 壁纸源 ----
    PEXELS_API_KEY: Optional[str] = None
    PIXABAY_API_KEY: Optional[str] = None

    # ---- 视频发布（浏览器自动化）----
    # 发布浏览器的代理地址。留空=自动探测系统代理；填 none/off=直连；填地址=强制用该地址。
    # 用于本机开了 VPN/代理时，让自动化浏览器也能加载目标站（如 B站 s1.hdslb.com）的静态资源。
    PUBLISH_BROWSER_PROXY: Optional[str] = None
    # 发布任务默认是否无头（true=后台无界面，false=显示浏览器窗口便于排查）
    # 注：实际运行值以 DB app_settings 为准（settings_store 启动时覆盖此字段）；
    #     此处仅作为 DB 无记录时的兜底默认 + .env 覆盖入口。
    PUBLISH_HEADLESS: bool = True
    # 发布各阶段超时（秒）。同样以 DB 为准，此处为兜底默认。
    # 大视频/慢网络时上传与转码易超时，默认给得较宽松。
    PUBLISH_TIMEOUT_GOTO: int = 90          # page.goto（上传页/登录页加载）
    PUBLISH_TIMEOUT_LOGIN_SCAN: int = 300   # 扫码登录最长等待
    PUBLISH_TIMEOUT_UPLOAD: int = 900       # 视频 upload_done 等待（上传+转码完成）
    PUBLISH_TIMEOUT_PUBLISH_BTN: int = 300  # 投稿按钮可点击等待（转码未完会 disabled）
    PUBLISH_TIMEOUT_SELECTOR: int = 10      # 选择器 fill/click visible 等待

    # ---- 渲染默认参数 ----
    DEFAULT_VIDEO_BITRATE: str = "4500k"
    DEFAULT_PRESET: str = "medium"
    DEFAULT_FPS: int = 30
    # 视频编码器：auto（自动探测，优先 NVENC）/ nvenc（强制硬件）/ libx264（强制CPU）/
    # h264_nvenc / hevc_nvenc / libx265 等具体编码器名
    VIDEO_ENCODER: str = "auto"

    # ---- 高潮检测 ----
    # 模式: energy（numpy 能量法，默认）/ llm（LLM 语义判断）
    CHORUS_DETECT_MODE: str = "energy"
    CHORUS_TARGET_LEN: float = 20.0  # 截取目标长度（秒）

    # ---- LLM 配置（OpenAI 兼容接口，用于 LLM 高潮检测等）----
    # 留空则禁用 LLM 相关功能
    LLM_API_KEY: Optional[str] = None
    LLM_BASE_URL: str = "https://open.bigmodel.cn/api/paas/v4"
    LLM_MODEL: str = "glm-4-flash"

    # ---- Agent 编排 LLM 配置（可选，未设置时复用上面的 LLM_* 配置）----
    AGENT_LLM_API_KEY: Optional[str] = None
    AGENT_LLM_BASE_URL: Optional[str] = None
    AGENT_LLM_MODEL: Optional[str] = None
    # Agent 是否自动执行（跳过方案确认）
    AGENT_AUTO_EXECUTE: bool = False

    # ---- Agent 上下文自动压缩 ----
    # 历史超过此 token 估算值时触发压缩（默认按 32k 窗口的 75%）
    AGENT_CONTEXT_MAX_TOKENS: int = 24000
    # 压缩时保留最近多少条消息原样（不动）
    AGENT_CONTEXT_KEEP_RECENT: int = 10
    # tool 返回超过此字符数才折叠（默认 20，几乎全折；调大可保留更多细节）
    AGENT_CONTEXT_TOOL_FOLD: int = 20

    # ---- 便捷派生属性 ----
    @property
    def db_url(self) -> str:
        db_path = (BACKEND_DIR / self.DATABASE_PATH).resolve()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        # aiosqlite 异步驱动
        return f"sqlite+aiosqlite:///{db_path.as_posix()}"

    @property
    def sync_db_url(self) -> str:
        """Alembic 迁移用的同步 URL。"""
        db_path = (BACKEND_DIR / self.DATABASE_PATH).resolve()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{db_path.as_posix()}"

    @property
    def media_dir(self) -> Path:
        p = Path(self.MEDIA_ROOT)
        if not p.is_absolute():
            p = BACKEND_DIR / p
        p = p.resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def netease_cookie_file(self) -> Path:
        p = Path(self.NETEASE_COOKIE_PATH)
        if not p.is_absolute():
            p = BACKEND_DIR / p
        return p.resolve()

    @property
    def fonts_dir(self) -> Path:
        """自带字体目录（存放免费可商用字体）。

        libass 的 subtitles 滤镜会通过 fontsdir 参数扫描此目录，
        ASS 里写 fontname 即可命中，无需在目标机器安装系统字体——
        便于跨平台/Docker 部署。
        """
        p = BACKEND_DIR / "data" / "fonts"
        p.mkdir(parents=True, exist_ok=True)
        return p.resolve()

    # 默认字幕字体（飞花宋体 FlyFlowerSong，SIL OFL 1.1 免费可商用）。
    # 同时给出 family name（ASS 用）与 ttf 文件名（drawtext 用 fontfile）。
    DEFAULT_FONT_FAMILY: str = "FlyFlowerSong"
    DEFAULT_FONT_FILE: str = "FlyFlowerSong.ttf"

    # 日语字体（Noto Serif JP = 思源宋体日文版，SIL OFL 1.1 免费可商用）。
    # 完整覆盖平/片假名与日文汉字；歌词/标题含假名或选用日语模板时使用。
    JP_FONT_FAMILY: str = "Noto Serif JP"
    JP_FONT_FILE: str = "NotoSerifJP-Regular.otf"

    @property
    def cors_origins(self) -> List[str]:
        return [self.FRONTEND_ORIGIN, "http://127.0.0.1:5173"]

    @field_validator("MEDIA_ROOT", "DATABASE_PATH")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("路径不能为空")
        return v


settings = Settings()


def media_subdir(name: str) -> Path:
    """返回 media_dir 下的子目录，确保存在。"""
    p = settings.media_dir / name
    p.mkdir(parents=True, exist_ok=True)
    return p
