"""多平台视频一键发布模块（浏览器自动化）。

从 LX_SmartClip 移植并精简适配，当前仅实现 bilibili（B站）。
后续扩展抖音/视频号等平台只需在 platform_registry 追加一条 PlatformConfig。

组件：
- _browser:         浏览器引擎定位（本地 Chrome/Edge 优先，包内 Chromium 兜底）
- _cookie:          cookie / storage_state 持久化
- _progress:        worker 子进程 stdout 进度上报协议
- _stealth:         stealth.min.js 反检测注入
- types:            PublishItem / PublishTaskPayload / PublishResult 数据契约
- platform_registry: 各平台配置（URL / 选择器 / 封面策略等）
- generic:          通用发布/登录流程（参数化各平台配置）
"""
from app.services.publish.browser._browser import (  # noqa: F401
    BrowserKind,
    resolve_browser,
)
from app.services.publish.browser.types import (  # noqa: F401
    IMPLEMENTED_PLATFORMS,
    PLATFORMS,
    PublishItem,
    PublishResult,
    PublishTaskPayload,
    TaskItemResult,
    is_implemented_platform,
    is_supported_platform,
)

__all__ = [
    "BrowserKind",
    "IMPLEMENTED_PLATFORMS",
    "PLATFORMS",
    "PublishItem",
    "PublishResult",
    "PublishTaskPayload",
    "TaskItemResult",
    "is_implemented_platform",
    "is_supported_platform",
    "resolve_browser",
]
