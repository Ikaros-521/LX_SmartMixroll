"""单首音乐视频合成管线。

输入：音频 + 背景(视频/图片/渐变) + ASS 字幕 + 标题/歌手 → MP4

核心 FFmpeg 命令结构（双层 filter）：
  [背景视频 循环] ─┐
                  ├─→ 叠加字幕 + drawtext(标题) + drawbox(进度条) → 输出
  [音频] ─────────┘

字幕用 libass 烧录（subtitles 滤镜），标题用 drawtext，进度条用 drawbox 动态绘制。
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.core.config import media_subdir, settings
from app.core.logging import get_logger
from app.services.render.ass_builder import SubtitleStyle, build_ass
from app.services.render.fonts import font_file_for, split_font_runs
from app.services.render.lyrics import ParsedLyrics, parse_lrc_file
from app.services.render.wallpaper import RESOLUTIONS, prepare_background
from app.tasks.ffmpeg import probe_duration, run_ffmpeg

logger = get_logger(__name__)


@dataclass
class ComposeInput:
    """合成单首视频的输入。"""
    audio_path: str
    lyrics: Optional[ParsedLyrics] = None
    lrc_path: Optional[str] = None       # 若提供且 lyrics 为空则从此读取
    title: str = ""
    artist: str = ""
    background_path: Optional[str] = None  # 视频/图片；None 则生成渐变
    ratio: str = "16:9"
    mode: str = "full"                   # full / high_chorus
    chorus_range: Optional[tuple[float, float]] = None  # high_chorus 时的截取区间
    style: Optional[SubtitleStyle] = None


@dataclass
class ComposeResult:
    success: bool
    output_path: str
    duration: float
    width: int
    height: int
    error: Optional[str] = None


# 标题/歌手 drawtext 用 fontfile 绝对路径，跨平台无需在系统安装字体。
# 字体文件跟随字幕样式的 fontname 动态解析（中文/日语字体均自带免费可商用）。
# 注意 ffmpeg drawtext 的 fontfile 里冒号要转义（"C\:/..."）。
def _drawtext_font(family: str | None) -> str:
    p = font_file_for(family)
    return str(p).replace("\\", "/").replace(":", r"\:")


def _drawtext_runs(
    text: str,
    family: str | None,
    *,
    fontsize: int,
    x: int,
    y: int,
    fontcolor: str,
    extra: str = "",
) -> list[str]:
    """按字形覆盖把文本切成多段 drawtext filter。

    单一 fontfile 无法覆盖中日混合文本（飞花宋体缺日式汉字、Noto Serif JP
    缺简体特有字），drawtext 又不像 libass 有自动字形回退——因此对文本
    split_font_runs 逐段用各自字体绘制，段间 x 坐标按 FreeType 度量推进
    （与 drawtext 渲染同源，误差可忽略）。单语言文本只会产出 1 段，
    与原单 drawtext 行为一致。
    """
    esc = _escape_drawtext(text)
    if not esc:
        return []

    parts: list[str] = []
    cur_x = float(x)
    for seg, seg_family in split_font_runs(text):
        seg_esc = _escape_drawtext(seg)
        if not seg_esc:
            continue
        # 段宽：用 PIL 以同字号读取该字体 FreeType 度量（失败按字宽估算）
        try:
            from PIL import ImageFont

            seg_w = ImageFont.truetype(str(font_file_for(seg_family)), fontsize).getlength(seg)
        except Exception:  # noqa: BLE001
            seg_w = fontsize * len(seg) * 0.7
        parts.append(
            f"drawtext=fontfile='{_drawtext_font(seg_family)}':text='{seg_esc}':"
            f"x={cur_x:.0f}:y={y}:fontsize={fontsize}:fontcolor={fontcolor}"
            + (f":{extra}" if extra else "")
        )
        cur_x += seg_w
    return parts


async def compose_clip(
    inp: ComposeInput,
    out_path: Path,
    *,
    on_progress=None,
) -> ComposeResult:
    """合成单首视频。

    on_progress: 回调 (progress: 0~1)
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = RESOLUTIONS.get(inp.ratio, RESOLUTIONS["16:9"])

    # 1. 探测音频时长 + 决定截取
    import os as _os
    audio_exists = _os.path.exists(inp.audio_path) if inp.audio_path else False
    audio_size = _os.path.getsize(inp.audio_path) if audio_exists else -1
    logger.info(
        "探测音频时长: path=%s exists=%s size=%s",
        inp.audio_path, audio_exists, audio_size,
    )
    audio_dur = await probe_duration(inp.audio_path)
    if audio_dur is None or audio_dur <= 0:
        err = (
            f"无法读取音频时长: path={inp.audio_path}, "
            f"exists={audio_exists}, size={audio_size}B. "
            f"请检查音频文件是否完整/损坏, 或确认 ffprobe/ffmpeg 是否已正确安装并可在 PATH 中调用"
        )
        logger.error(err)
        return ComposeResult(False, "", 0, w, h, error=err)

    if inp.mode == "high_chorus" and inp.chorus_range:
        start_t, end_t = inp.chorus_range
        duration = max(5.0, min(end_t, audio_dur) - max(0, start_t))
        audio_ss = max(0, start_t)
    else:
        duration = audio_dur
        audio_ss = 0.0

    logger.info(
        "合成: audio=%s dur=%.1fs ratio=%s mode=%s",
        Path(inp.audio_path).name, duration, inp.ratio, inp.mode,
    )

    # 2. 准备背景
    work_dir = media_subdir("clips") / "_work"
    bg_path, is_loop = await prepare_background(
        inp.background_path, inp.ratio, duration, work_dir,
        label=Path(inp.audio_path).stem[:20],
    )

    # 3. 生成 ASS 字幕
    style = inp.style or _default_style(inp.ratio)
    lyrics = inp.lyrics
    if lyrics is None and inp.lrc_path:
        lyrics = parse_lrc_file(inp.lrc_path)
    if lyrics is None:
        lyrics = ParsedLyrics(lines=[])

    ass_path = out_path.parent / f"{out_path.stem}.ass"
    build_ass(lyrics, duration=duration, style=style, out_path=ass_path)

    # 4. 构建 FFmpeg 命令
    # 视频滤镜链：循环背景 + 字幕烧录 + 标题 + 进度条
    vf_parts: list[str] = []

    # 字幕烧录（libass）。注意 ass 路径在 Windows 需转义。
    # fontsdir 指向自带字体目录，让 ASS 里的 fontname 能命中项目内置的
    # 免费可商用字体（飞花宋体），不依赖目标机器的系统字体。
    ass_path_escaped = _escape_filter_path(ass_path)
    fontsdir_escaped = _escape_filter_path(settings.fonts_dir)
    vf_parts.append(
        f"subtitles='{ass_path_escaped}':fontsdir='{fontsdir_escaped}'"
    )

    # 标题（左上角）。字体与字幕样式一致（如日语模板/日语歌词时用日语字体）。
    # 中日混合标题按字形覆盖切成多段 drawtext（单一字体会有缺字豆腐块）。
    title_y = 40
    vf_parts.extend(
        _drawtext_runs(
            inp.title or "", style.fontname, fontsize=42,
            x=50, y=title_y, fontcolor="white@0.92",
            extra="shadowx=1:shadowy=1:shadowcolor=black@0.6",
        )
    )
    vf_parts.extend(
        _drawtext_runs(
            inp.artist or "", style.fontname, fontsize=28,
            x=50, y=title_y + 56, fontcolor="white@0.7",
        )
    )

    # 进度条（底部）动态宽度
    bar_y = h - 8
    # 进度条背景
    vf_parts.append(f"drawbox=x=0:y={bar_y}:w={w}:h=6:color=white@0.15:t=fill")
    # 进度条前景：用 time/duration 计算比例
    # ffmpeg drawbox 的 w 不能动态，但可以用 't/duration*iw' 表达式（部分版本支持）
    # 退而求其次：用 drawtext 显示时间，进度条用近似静态。这里用表达式尝试
    try:
        vf_parts.append(
            f"drawbox=x=0:y={bar_y}:w='t/{duration:.3f}*{w}':h=6:"
            f"color=0x66ccff@0.9:t=fill"
        )
    except Exception:
        pass

    vf = ",".join(vf_parts)

    # 音频截取参数
    audio_args = []
    if audio_ss > 0:
        audio_args += ["-ss", f"{audio_ss:.3f}"]
    audio_args += ["-t", f"{duration:.3f}"]

    # 背景循环
    bg_args = ["-stream_loop", "-1", "-i", str(bg_path)] if is_loop else ["-i", str(bg_path)]

    from app.services.render.ffmpeg_args import video_encode_args, audio_encode_args

    args = [
        *bg_args,                          # 输入 0：背景视频
        "-i", inp.audio_path,              # 输入 1：音频
        *audio_args,                       # 截取
        "-filter_complex", f"[0:v]{vf}[v]",
        "-map", "[v]",
        "-map", "1:a",
        *video_encode_args(),
        *audio_encode_args(),
        "-shortest",
        "-t", f"{duration:.3f}",
        "-movflags", "+faststart",
        str(out_path),
    ]

    res = await run_ffmpeg(
        args, total_duration=duration, on_progress=on_progress, label="compose"
    )
    if not res.success:
        return ComposeResult(False, "", 0, w, h, error=res.error_message())

    return ComposeResult(
        success=True,
        output_path=str(out_path),
        duration=duration,
        width=w,
        height=h,
    )


def _default_style(ratio: str) -> SubtitleStyle:
    """按宽高比给默认字幕样式（保持与 SubtitleStyle 默认可读性一致）。"""
    if ratio == "9:16":
        return SubtitleStyle(
            fontsize=60,
            alignment=2,
            margin_v=180,
            outline=5.0,
            shadow=3.0,
            bold=-1,
        )
    return SubtitleStyle(
        fontsize=64,
        alignment=2,
        margin_v=90,
        outline=5.0,
        shadow=3.0,
        bold=-1,
    )


def style_from_layout(layout: dict | None, ratio: str) -> tuple[SubtitleStyle, bool]:
    """从模板 layout_json 构建字幕样式。

    识别顶层 "font": {"family": ...} → 字体家族（如日语模板指定 Noto Serif JP）。
    字号等其余样式仍由 _default_style 权威决定（模板字号尚未接线，
    避免改变既有默认模板的渲染效果）。

    返回 (样式, 是否显式指定字体)。font_explicit=True 表示模板锁定了
    字体（如日语模板），调用方不应再对其做语言自动回退。
    """
    style = _default_style(ratio)
    layout = layout or {}
    font_explicit = False

    font_cfg = layout.get("font") or {}
    if isinstance(font_cfg, dict) and (font_cfg.get("family") or "").strip():
        style.fontname = font_cfg["family"].strip()
        font_explicit = True

    return style, font_explicit


def _escape_filter_path(path) -> str:
    """转义 filtergraph 选项里的文件路径（subtitles/fontsdir 等使用）。

    ffmpeg filtergraph 解析规则：
      - 反斜杠、冒号是结构字符，需转义（Windows 盘符 C: → C\\:）
      - 路径放进 '...' 单引号里可避免逗号/冒号歧义，但单引号本身
        在引号串内无法用反斜杠转义——一旦路径含单引号（如歌名
        "That's"），引号串会在撇号处提前结束，导致后续选项解析错位。
        解决办法：把单引号整体替换成等价可见但不冲突的字符。
        这里换成 ’（U+2019 右单引号），视觉接近且不破坏 filtergraph。
    """
    s = str(path).replace("\\", "/")
    s = s.replace(":", r"\:")
    s = s.replace("'", "\u2019")
    return s


def _escape_drawtext(text: str) -> str:
    """转义 drawtext 的 text 内容（防止特殊字符破坏命令）。"""
    if not text:
        return ""
    # drawtext 里冒号、引号、单引号、反斜杠、% 需处理
    text = text.replace("\\", "\\\\")
    text = text.replace(":", "\\:")
    text = text.replace("'", "\\'")
    text = text.replace("%", "\\%")
    return text
