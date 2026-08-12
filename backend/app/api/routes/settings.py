"""应用设置 API 路由。

挂在 /api/v1/settings 下，提供：
- GET  /settings       → 当前设置（含字段元信息：label/min/max/描述）
- PUT  /settings       → 部分更新（校验码率格式、超时范围）
- POST /settings/reset → 重置为默认值

设置存于 DB app_settings 单行表；更新后由 settings_store 回写到
app.core.config.settings 单例，使码率/preset/fps/headless/超时即时生效
（合成链路读 settings.DEFAULT_* 自动拿到新值；发布超时经 PublishTaskPayload 注入子进程）。

注意：preset 改动后 hwaccel 编码器探测结果含缓存 preset，完全生效需重启；
      路由响应里会标注此项。
"""
from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services import settings_store

router = APIRouter(prefix="/settings", tags=["settings"])


# ── 字段元信息（供前端渲染表单 + Tooltip）──────────────────────────────────
# 注意：改 video_preset 后编码器探测缓存不会自动刷新，需重启后端才完全生效。
_FIELD_META: dict[str, dict] = {
    "video_bitrate": {
        "label": "视频码率", "group": "render", "unit": "",
        "description": "合成视频的目标码率。值越大画质越好、文件越大、上传越慢。格式如 4500k / 6M。",
        "placeholder": "4500k",
    },
    "video_preset": {
        "label": "编码预设", "group": "render", "unit": "",
        "description": "libx264 速度预设（ultrafast 最快/质量低 ~ veryslow 最慢/质量高）。"
                       "NVENC 自动用数字预设。注意：修改此项需重启后端才完全生效。",
    },
    "video_fps": {
        "label": "帧率", "group": "render", "unit": "fps",
        "description": "合成视频帧率。常用 30 / 60。",
        "min": 1, "max": 120,
    },
    "publish_headless": {
        "label": "发布无头模式", "group": "publish", "unit": "",
        "description": "开启=后台无界面运行（推荐）；关闭=显示浏览器窗口，便于排查发布失败。"
                       "扫码登录始终会弹出可见窗口。",
    },
    "publish_timeout_goto": {
        "label": "页面加载超时", "group": "publish", "unit": "秒",
        "description": "打开上传页/登录页的等待上限。网络慢或代理环境下可调大。",
        "min": 10, "max": 600,
    },
    "publish_timeout_login_scan": {
        "label": "扫码登录等待", "group": "publish", "unit": "秒",
        "description": "等待用户完成扫码登录的最长时间。",
        "min": 60, "max": 1800,
    },
    "publish_timeout_upload": {
        "label": "上传/转码等待", "group": "publish", "unit": "秒",
        "description": "等待视频上传 + 平台转码完成的最长时间。大视频/高码率需调大，"
                       "超时会导致「等待上传完成超时」。",
        "min": 60, "max": 3600,
    },
    "publish_timeout_publish_btn": {
        "label": "投稿按钮等待", "group": "publish", "unit": "秒",
        "description": "等待「立即投稿」按钮变为可点击的最长时间（转码未完会 disabled）。",
        "min": 30, "max": 1800,
    },
    "publish_timeout_selector": {
        "label": "元素定位等待", "group": "publish", "unit": "秒",
        "description": "填写标题/上传封面等操作时，等待页面元素出现的超时。",
        "min": 3, "max": 120,
    },
}


# ── 请求/响应 schema ────────────────────────────────────────────────────────
class SettingsUpdate(BaseModel):
    """部分更新请求。所有字段可选，仅传入的字段会被更新。"""
    video_bitrate: str | None = Field(None, description="如 4500k / 6M")
    video_preset: str | None = None
    video_fps: int | None = None
    publish_headless: bool | None = None
    publish_timeout_goto: int | None = None
    publish_timeout_login_scan: int | None = None
    publish_timeout_upload: int | None = None
    publish_timeout_publish_btn: int | None = None
    publish_timeout_selector: int | None = None


def _row_to_dict(row) -> dict:
    """把 AppSetting 行转成前端友好的 dict（值 + 元信息）。"""
    values: dict = {}
    for col in row.__table__.columns:
        if col.name in ("id", "created_at", "updated_at"):
            continue
        val = getattr(row, col.name)
        meta = _FIELD_META.get(col.name, {})
        values[col.name] = {
            "value": val,
            "label": meta.get("label", col.name),
            "group": meta.get("group", "other"),
            "unit": meta.get("unit", ""),
            "description": meta.get("description", ""),
            "min": meta.get("min"),
            "max": meta.get("max"),
            "placeholder": meta.get("placeholder"),
        }
    return values


@router.get("")
async def get_settings() -> dict:
    """返回当前设置（值 + 字段元信息）。"""
    row = await settings_store.get_settings()
    return {"settings": _row_to_dict(row)}


@router.put("")
async def update_settings(body: SettingsUpdate) -> dict:
    """部分更新设置。更新后即时回写到 settings 单例生效。"""
    data = body.model_dump(exclude_none=True)

    # 校验码率格式：数字 + 单位（k/K/M/M）
    if "video_bitrate" in data:
        vb = str(data["video_bitrate"]).strip()
        if not re.match(r"^\d+(\.\d+)?[kKmM]$", vb):
            raise HTTPException(400, "码率格式错误，应为数字+单位，如 4500k 或 6M")
        data["video_bitrate"] = vb

    # 校验数值范围
    for fname, meta in _FIELD_META.items():
        if fname in data and isinstance(data[fname], int):
            if meta.get("min") is not None and data[fname] < meta["min"]:
                raise HTTPException(400, f"{meta['label']} 不能小于 {meta['min']}")
            if meta.get("max") is not None and data[fname] > meta["max"]:
                raise HTTPException(400, f"{meta['label']} 不能大于 {meta['max']}")

    row = await settings_store.update_settings(data)
    return {"settings": _row_to_dict(row), "ok": True}


@router.post("/reset")
async def reset_settings() -> dict:
    """重置为默认值。"""
    row = await settings_store.reset_settings()
    return {"settings": _row_to_dict(row), "ok": True}
