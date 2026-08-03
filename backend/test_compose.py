"""端到端合成管线验证脚本（不依赖数据库）。

生成测试素材（短音频 + 测试歌词）→ 跑完整合成 → 验证输出视频。
用法: python test_compose.py
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

# 让 backend/ 在 path
BACKEND = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND))

from app.core.logging import get_logger, setup_logging
from app.services.render.compose import ComposeInput, compose_clip
from app.services.render.lyrics import LyricLine, ParsedLyrics

logger = get_logger("test_compose")


async def gen_test_audio(out_path: Path, duration: float = 12.0) -> str:
    """用 ffmpeg 生成一段测试音频（正弦波扫频 + 简单节拍）。"""
    from app.tasks.ffmpeg import run_ffmpeg

    # 用 aevalsrc 生成一段变化的音调
    args = [
        "-f", "lavfi",
        "-i", f"sine=frequency=440:duration={duration:.1f}",
        "-af", "volume=0.3,aecho=0.8:0.9:1000:0.3",
        "-c:a", "aac",
        "-b:a", "128k",
        "-t", f"{duration:.1f}",
        str(out_path),
    ]
    res = await run_ffmpeg(args, total_duration=duration, label="gen_audio")
    if not res.success:
        raise RuntimeError(f"生成测试音频失败: {res.error_message()}")
    return str(out_path)


async def make_test_lyrics() -> ParsedLyrics:
    """构造测试歌词。"""
    return ParsedLyrics(
        title="测试歌曲",
        artist="LX SmartMixroll",
        lines=[
            LyricLine(1.0, "♪ 这是第一行歌词 ♪"),
            LyricLine(3.5, "逐行高亮字幕效果"),
            LyricLine(6.0, "LX SmartMixroll 合成测试"),
            LyricLine(8.5, "♪ 最后一行 ♪"),
        ],
    )


async def main() -> int:
    setup_logging()

    work_dir = BACKEND / "data" / "_test_compose"
    work_dir.mkdir(parents=True, exist_ok=True)

    # 1. 生成测试音频
    audio_path = work_dir / "test_audio.aac"
    if not audio_path.exists():
        logger.info("生成测试音频...")
        await gen_test_audio(audio_path, duration=12.0)
    logger.info("测试音频: %s (%.1f KB)", audio_path.name, audio_path.stat().st_size / 1024)

    # 2. 测试歌词
    lyrics = await make_test_lyrics()

    results: list[tuple[str, str]] = []

    # 3. 场景 A：16:9 无背景（渐变）
    logger.info("\n=== 场景 A: 16:9 渐变背景 ===")
    out_a = work_dir / "out_16x9_gradient.mp4"
    r = await compose_clip(
        ComposeInput(
            audio_path=str(audio_path),
            lyrics=lyrics,
            title="测试歌曲 - 渐变背景",
            artist="LX SmartMixroll",
            background_path=None,
            ratio="16:9",
            mode="full",
        ),
        out_path=out_a,
        on_progress=lambda p: logger.info("  进度 %d%%", int(p * 100)) if int(p * 100) % 25 == 0 else None,
    )
    results.append(("16:9 渐变", "✓" if r.success else f"✗ {r.error}"))
    if r.success:
        logger.info("✓ 输出: %s (%.1f KB, %dx%d, %.1fs)",
                    out_a.name, out_a.stat().st_size / 1024, r.width, r.height, r.duration)

    # 4. 场景 B：9:16 竖屏渐变
    logger.info("\n=== 场景 B: 9:16 竖屏渐变背景 ===")
    out_b = work_dir / "out_9x16_gradient.mp4"
    r2 = await compose_clip(
        ComposeInput(
            audio_path=str(audio_path),
            lyrics=lyrics,
            title="竖屏测试",
            artist="LX SmartMixroll",
            background_path=None,
            ratio="9:16",
            mode="full",
        ),
        out_path=out_b,
    )
    results.append(("9:16 渐变", "✓" if r2.success else f"✗ {r2.error}"))
    if r2.success:
        logger.info("✓ 输出: %s (%.1f KB)", out_b.name, out_b.stat().st_size / 1024)

    # 5. 场景 C：high_chorus 截取模式
    logger.info("\n=== 场景 C: 16:9 截取高潮 (5s-10s) ===")
    out_c = work_dir / "out_chorus.mp4"
    r3 = await compose_clip(
        ComposeInput(
            audio_path=str(audio_path),
            lyrics=lyrics,
            title="高潮截取测试",
            ratio="16:9",
            mode="high_chorus",
            chorus_range=(5.0, 10.0),
        ),
        out_path=out_c,
    )
    results.append(("高潮截取", "✓" if r3.success else f"✗ {r3.error}"))
    if r3.success:
        logger.info("✓ 输出: %s (%.1fs, 应≈5s)", out_c.name, r3.duration)

    # 汇总
    logger.info("\n========== 测试结果汇总 ==========")
    for name, status in results:
        logger.info("  %s: %s", name, status)

    if all(s.startswith("✓") for _, s in results):
        logger.info("\n✓✓✓ 全部场景通过！合成管线工作正常。")
        logger.info("输出目录: %s", work_dir)
        return 0
    logger.error("\n✗ 有场景失败，请检查上方日志")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
