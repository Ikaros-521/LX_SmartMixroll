"""素材源：Pixabay / Pexels（均支持图片 + 视频）。

对外暴露统一的 search(source, ...) 调度 + MaterialMeta 与下载工具。
"""
from app.services.wallpaper import pexels, pixabay
from app.services.wallpaper.base import (
    MaterialMeta,
    ProviderNotConfigured,
    download_file,
    guess_ext,
)

SUPPORTED_SOURCES = ("pixabay", "pexels")


def is_configured(source: str) -> bool:
    """该源是否已配置 API Key。"""
    if source == "pixabay":
        return pixabay.is_configured()
    if source == "pexels":
        return pexels.is_configured()
    return False


async def search(
    source: str,
    keyword: str,
    media_type: str = "image",
    limit: int = 20,
    orientation: str | None = None,
) -> list[MaterialMeta]:
    """按 source 分发到对应素材源的搜索。未配置 Key 抛 ProviderNotConfigured。"""
    if source == "pixabay":
        if not pixabay.is_configured():
            raise ProviderNotConfigured("未配置 PIXABAY_API_KEY（请在 .env 中设置）")
        return await pixabay.search(keyword, media_type, limit, orientation)
    if source == "pexels":
        if not pexels.is_configured():
            raise ProviderNotConfigured("未配置 PEXELS_API_KEY（请在 .env 中设置）")
        return await pexels.search(keyword, media_type, limit, orientation)
    raise ProviderNotConfigured(f"未知素材源: {source}（支持 pixabay / pexels）")


__all__ = [
    "MaterialMeta",
    "ProviderNotConfigured",
    "SUPPORTED_SOURCES",
    "is_configured",
    "search",
    "download_file",
    "guess_ext",
]
