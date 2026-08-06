"""各平台的配置注册表（URL、登录检测、上传选择器等）。

从 LX_SmartClip 移植，精简为只保留 bilibili 一条配置；
其余平台预留 PlatformConfig 结构，后续扩展只需在此追加一条并在
bili_worker 的分流处（届时改名 worker）补对应分支即可。

所有平台共享通用发布流程（generic.py），仅差异点通过 PlatformConfig 表达。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class PlatformConfig:
    """单个平台的发布配置。字段含义见各属性注释。"""
    name: str                          # 平台标识（与 types.PLATFORM_META key 一致）
    label: str                         # 中文名
    creator_home: str                  # 创作者中心首页（登录页）
    upload_url: str                    # 视频上传页 URL
    # 登录态判定：登录成功后 URL 会包含此片段
    logged_in_url_fragment: str
    # 登录页上"扫码登录"按钮文案（用于检测登录 UI 是否还在）
    login_btn_text: str = "扫码登录"
    # 上传页文件 input 选择器（用于 set_input_files）
    upload_input_selector: str = "input[type='file']"
    # 标题输入框选择器
    title_selector: str = ""
    # 描述/正文输入框选择器（contenteditable div）
    desc_selector: str = ""
    # 发布按钮文案
    publish_btn_text: str = "发布"
    # 发布成功后 URL 包含的片段
    publish_success_fragment: str = ""
    # 视频上传/转码完成的检测选择器（逗号分隔多候选）。
    # 任一可见即认为上传完成（如「重新上传」按钮、上传完成提示文本）。
    # 留空则退化成「固定等待」粗等策略。
    upload_done_selector: str = ""
    # 上传/转码失败的检测选择器（逗号分隔多候选）
    upload_fail_selector: str = ""
    # 发布成功的 URL 片段候选（逗号分隔），任一命中即成功。
    publish_success_url_fragments: str = ""
    # 发布成功的页面元素选择器（逗号分隔，如「发布成功」弹窗/Toast）
    publish_success_selector: str = ""
    # 封面处理策略：
    #   ""             = 不处理
    #   "auto_cut"     = 点击「添加封面/选择封面」后应用视频自动截取的第一帧
    #   "upload_cover" = 用 item.cover_path 上传自定义封面（无 cover_path 时回退 auto_cut）
    cover_strategy: str = ""
    cover_entry_selector: str = ""
    cover_confirm_selector: str = ""
    # 创作声明处理（B站必选下拉框）
    originality_selector: str = ""
    originality_target_text: str = "内容为自制"
    # 平台专用的发布点击 JS（穿透 closed shadow DOM 等）。留空=常规 DOM 点击。
    publish_click_js: str = ""
    # 发布后二级确认弹窗（视频号等）。留空=无二级确认。
    confirm_dialog_selector: str = ""
    confirm_btn_selector: str = ""
    risk: str = "normal"
    verified: bool = False
    note: str = ""


# ── 各平台配置 ──────────────────────────────────────────────────────────────
PLATFORM_CONFIGS: dict[str, PlatformConfig] = {
    "bilibili": PlatformConfig(
        name="bilibili",
        label="哔哩哔哩",
        creator_home="https://member.bilibili.com/platform/home",
        upload_url="https://member.bilibili.com/platform/upload/video/frame",
        logged_in_url_fragment="member.bilibili.com",
        login_btn_text="扫码登录",
        upload_input_selector="input[type='file']",
        title_selector='input[placeholder*="标题"]',
        desc_selector='div[contenteditable="true"], textarea',
        publish_btn_text="立即投稿",
        publish_success_fragment="upload/report",
        # B站上传/转码完成检测：视频卡片出现「重新上传」按钮，或上传区出现完成提示
        upload_done_selector=(
            'button:has-text("重新上传"),'
            '.video-upload-item:has-text("重新上传"),'
            'a:has-text("重新上传"),'
            ':has-text("上传完成"),'
            ':has-text("点击添加封面")'
        ),
        upload_fail_selector=(
            ':has-text("上传失败"),'
            ':has-text("转码失败")'
        ),
        # 投稿成功跳转候选：投稿管理页 / 提交成功页
        publish_success_url_fragments="upload/report,upload/submitted",
        publish_success_selector=':has-text("稿件投递成功"),:has-text("投稿成功")',
        # 封面（必填）：有 cover_path 则上传自定义封面，无则回退自动截帧
        cover_strategy="upload_cover",
        cover_entry_selector=(
            '.video-cover-list .video-cover-upload-btn,'
            '.video-cover-list .upload-trigger,'
            'button:has-text("添加封面"),'
            'button:has-text("选择封面"),'
            '.video-cover:has-text("添加封面")'
        ),
        cover_confirm_selector=(
            '.cover-cropper-wrap button:has-text("完成"),'
            '.cover-upload-wrap button:has-text("完成"),'
            'button:has-text("截取封面"),'
            '.van-modal button:has-text("完成"),'
            'button.btn:has-text("完成")'
        ),
        # 创作声明（B站必选下拉框）
        originality_selector=(
            '.creation-statement-container,'
            '.form-item:has(.creation-statement-container),'
            '.bcc-select:has(input.bcc-select-input-inner[placeholder*="创作声明"])'
        ),
        originality_target_text="内容无需标注",
        risk="low",
        verified=False,
        note="B站上传/转码较慢，已加完成检测；封面+原创声明为必填项；后续可叠加官方 API（更稳定）",
    ),
}


def get_config(platform: str) -> PlatformConfig | None:
    return PLATFORM_CONFIGS.get(platform)


def implemented_platforms() -> list[str]:
    """所有已配置（可发布）的平台。"""
    return list(PLATFORM_CONFIGS.keys())
