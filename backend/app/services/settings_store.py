"""应用设置的 DB 访问层。

职责：
1. ensure_settings_row()：启动时确保 app_settings 表存在一行（用 config.py 默认值初始化）
2. get_settings()：读取设置行，并把字段值回写到 app.core.config.settings 单例，
   使所有读 settings.DEFAULT_VIDEO_BITRATE / settings.PUBLISH_HEADLESS 等的代码
   即时拿到最新值（合成 ffmpeg 参数、preset 等无需改动调用处）。
3. update_settings()：部分更新，更新后同样回写到 settings 单例。
4. get_publish_timeouts()：返回发布各阶段超时的 dict，供 PublishTaskPayload 注入子进程。

为什么用「回写 settings 单例」而非逐处读 DB：
- 合成链路有 8+ 处调用 video_encode_args() / 读 settings.DEFAULT_FPS，
  逐处改成 await get_settings() 侵入大、易漏；回写单例后这些代码零改动即生效。
- settings 是进程级单例，回写后对本进程所有后续读取立即生效。
- 发布 worker 是独立子进程，超时通过 task.json（PublishTaskPayload.timeouts）传递，
  不依赖 settings 单例回写（子进程有自己的 settings）。

注意：preset 改动后，hwaccel 的编码器探测结果会被缓存（含 preset），
      改 preset 需重启或清缓存才完全生效——设置页会提示用户。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.core.config import settings
from app.db.session import db_session
from app.models.app_settings import GLOBAL_SETTINGS_ID, AppSetting

# AppSetting 字段名 → settings 单例上的属性名（用于回写）
# 字段名一致则直接映射；不一致在此显式映射。
_FIELD_TO_SETTINGS_ATTR: dict[str, str] = {
    "video_bitrate": "DEFAULT_VIDEO_BITRATE",
    "video_preset": "DEFAULT_PRESET",
    "video_fps": "DEFAULT_FPS",
    "publish_headless": "PUBLISH_HEADLESS",
    "publish_timeout_goto": "PUBLISH_TIMEOUT_GOTO",
    "publish_timeout_login_scan": "PUBLISH_TIMEOUT_LOGIN_SCAN",
    "publish_timeout_upload": "PUBLISH_TIMEOUT_UPLOAD",
    "publish_timeout_publish_btn": "PUBLISH_TIMEOUT_PUBLISH_BTN",
    "publish_timeout_selector": "PUBLISH_TIMEOUT_SELECTOR",
}

# 发布超时字段名（task.json timeous dict 的 key 用简短名）
_TIMEOUT_FIELDS: dict[str, str] = {
    "publish_timeout_goto": "goto",
    "publish_timeout_login_scan": "login_scan",
    "publish_timeout_upload": "upload",
    "publish_timeout_publish_btn": "publish_btn",
    "publish_timeout_selector": "selector",
}


async def ensure_settings_row() -> AppSetting:
    """确保 app_settings 表有一行（首次启动写入种子行）。

    幂等：已存在则直接返回。用 config.py 当前默认值初始化，
    这样 .env 覆盖的值在首次建行时也会被采纳。
    """
    async with db_session() as s:
        row = await s.get(AppSetting, GLOBAL_SETTINGS_ID)
        if row is not None:
            return row
        row = AppSetting(
            id=GLOBAL_SETTINGS_ID,
            video_bitrate=settings.DEFAULT_VIDEO_BITRATE,
            video_preset=settings.DEFAULT_PRESET,
            video_fps=settings.DEFAULT_FPS,
            publish_headless=settings.PUBLISH_HEADLESS,
            publish_timeout_goto=settings.PUBLISH_TIMEOUT_GOTO,
            publish_timeout_login_scan=settings.PUBLISH_TIMEOUT_LOGIN_SCAN,
            publish_timeout_upload=settings.PUBLISH_TIMEOUT_UPLOAD,
            publish_timeout_publish_btn=settings.PUBLISH_TIMEOUT_PUBLISH_BTN,
            publish_timeout_selector=settings.PUBLISH_TIMEOUT_SELECTOR,
        )
        s.add(row)
        await s.commit()
        await s.refresh(row)
        return row


def _apply_to_settings(row: AppSetting) -> None:
    """把 DB 行的字段值回写到 settings 单例（即时生效）。"""
    for field, attr in _FIELD_TO_SETTINGS_ATTR.items():
        try:
            setattr(settings, attr, getattr(row, field))
        except Exception:
            # settings 是 pydantic-settings，字段类型校验可能拒绝非法值；忽略保持旧值
            pass


async def get_settings() -> AppSetting:
    """读取设置行并回写到 settings 单例。

    若行不存在（理论不会，ensure_settings_row 已在启动时建），先建行。
    """
    row = await ensure_settings_row()
    _apply_to_settings(row)
    return row


async def update_settings(partial: dict[str, Any]) -> AppSetting:
    """部分更新设置（仅允许 _FIELD_TO_SETTINGS_ATTR 中的字段）。

    更新后立即回写到 settings 单例，对后续合成/发布即时生效。
    返回更新后的完整行。
    """
    allowed = set(_FIELD_TO_SETTINGS_ATTR.keys())
    updates = {k: v for k, v in partial.items() if k in allowed and v is not None}
    if not updates:
        return await get_settings()

    async with db_session() as s:
        row = await s.get(AppSetting, GLOBAL_SETTINGS_ID)
        if row is None:
            # 理论不会，兜底建行
            await ensure_settings_row()
            row = await s.get(AppSetting, GLOBAL_SETTINGS_ID)
        for k, v in updates.items():
            setattr(row, k, v)
        await s.commit()
        await s.refresh(row)
    _apply_to_settings(row)
    return row


async def reset_settings() -> AppSetting:
    """重置为 config.py 默认值（不删行，原地重置）。"""
    return await update_settings({
        "video_bitrate": "4500k",
        "video_preset": "medium",
        "video_fps": 30,
        "publish_headless": True,
        "publish_timeout_goto": 90,
        "publish_timeout_login_scan": 300,
        "publish_timeout_upload": 900,
        "publish_timeout_publish_btn": 300,
        "publish_timeout_selector": 10,
    })


def get_publish_timeouts(row: AppSetting) -> dict[str, int]:
    """从设置行提取发布超时 dict（key 为简短名，供 worker 使用）。"""
    return {short: int(getattr(row, long)) for long, short in _TIMEOUT_FIELDS.items()}


async def get_publish_timeouts_current() -> dict[str, int]:
    """读取当前发布超时 dict（回写 settings 单例 + 提取超时）。"""
    row = await get_settings()
    return get_publish_timeouts(row)
