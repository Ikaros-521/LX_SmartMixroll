"""下载后音频文件校验（网易云 / 酷我共用）。

拦截三类坏文件，避免其混入曲库后在合成阶段才暴露：
- 非音频内容（接口返回的 HTML 错误页等）
- 截断的不完整音频
- 试听片段（30~60s，非 VIP 账号常见）
"""
from __future__ import annotations

import os
from typing import Optional

from app.core.logging import get_logger

logger = get_logger(__name__)

# 实测时长低于预期的比例阈值（低于则疑似试听片段/截断）
_MIN_DURATION_RATIO = 0.6
# 实测与预期时长的绝对差阈值（秒）
_MAX_DURATION_DIFF = 15.0
# 实测时长绝对下限（秒），再短的音频对混剪无意义
_MIN_ABS_DURATION = 5.0


async def validate_audio_file(
    path: str,
    expected_duration: Optional[float],
) -> tuple[bool, Optional[float], Optional[str]]:
    """校验下载到本地的音频文件是否可用。

    返回 (ok, actual_duration, error)：
    - ok=False 时 error 说明拒绝原因，调用方应删除文件并标记下载失败
    - actual_duration 为 ffprobe 实测时长（秒），探测失败为 None
    - ffprobe 不可用（未安装）时跳过校验放行，仅记日志（合成本来就依赖 ffmpeg）
    """
    # lazy import：app.tasks.ffmpeg 只依赖 core，运行期导入避免 services→tasks 的初始化顺序耦合
    from app.tasks.ffmpeg import probe_duration

    if not path or not os.path.exists(path) or os.path.getsize(path) < 1024:
        return False, None, "音频文件缺失或过小，下载未完成"

    try:
        actual = await probe_duration(path)
    except Exception as e:  # noqa: BLE001
        logger.warning("音频时长探测异常 %s: %s", path, e)
        actual = None

    # probe_duration 探测失败有两类原因：文件损坏 / ffprobe+ffmpeg 均不可用。
    # 后者属环境问题，跳过校验放行（合成本就依赖 ffmpeg，正常环境不会走到这）。
    if actual is None:
        import shutil

        from app.core.config import settings
        from app.tasks.ffmpeg import _which_bin
        has_ffprobe = shutil.which(_which_bin("ffprobe", settings.FFPROBE_BIN)) is not None
        has_ffmpeg = shutil.which(_which_bin("ffmpeg", settings.FFMPEG_BIN)) is not None
        if not has_ffprobe and not has_ffmpeg:
            logger.warning("ffmpeg/ffprobe 均不可用，跳过音频校验: %s", path)
            return True, None, None
        return False, None, "无法解码音频文件（内容损坏或并非音频）"

    if actual < _MIN_ABS_DURATION:
        return False, actual, f"音频实测时长仅 {actual:.0f} 秒，疑似无效片段"

    if expected_duration and expected_duration >= _MIN_ABS_DURATION:
        if actual < expected_duration * _MIN_DURATION_RATIO or \
                abs(expected_duration - actual) > _MAX_DURATION_DIFF:
            return False, actual, (
                f"音频实测时长 {actual:.0f} 秒与预期 {expected_duration:.0f} 秒不符，"
                "疑似试听片段或下载不完整"
            )

    return True, actual, None
