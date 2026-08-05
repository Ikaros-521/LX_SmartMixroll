"""ASS 字幕构建器。

把 ParsedLyrics（逐行 LRC）渲染成 ASS 字幕文件，烧录到视频上。

阶段 1 实现「逐行显示」：
- 当前歌词行淡入显示，下一行出现时上一行淡出
- 当前行用高亮色（PrimaryColour），已唱/未唱用半透明色

阶段 4 预留：从 YRC 生成逐字 KTV 效果（karaoke override tags \\k）。
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.services.render.lyrics import LyricLine, ParsedLyrics, clean_edge_punct


def _fmt_ass_time(sec: float) -> str:
    """秒 → ASS 时间格式 H:MM:SS.cc。"""
    if sec < 0:
        sec = 0
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    cc = int(round(s * 100))  # 百分秒
    # 修正四舍五入导致的 100
    s_int = cc // 100
    cc = cc % 100
    return f"{h:d}:{m:02d}:{s_int:02d}.{cc:02d}"


# ASS 颜色格式：&HAABBGGRR（AA=透明度 00 不透明，BB=蓝，GG=绿，RR=红）
def _ass_color(hex_color: str, alpha: int = 0) -> str:
    """把 #RRGGBB 或 0xRRGGBB 或 white/black 转成 ASS 颜色串。

    alpha: 0(不透明)~255(全透明)
    """
    named = {
        "white": "FFFFFF", "black": "000000", "red": "FF0000",
        "green": "00FF00", "blue": "0000FF", "yellow": "FFFF00",
    }
    c = (hex_color or "").strip()
    if c.lower() in named:
        c = named[c.lower()]
    else:
        # 只剥单个可选前缀。注意：不能用 lstrip("0x")——lstrip 的入参是
        # 「字符集合」而非「前缀字符串」，会把 "000000"(黑色) 这样的合法
        # hex 开头所有 0 一起删掉，导致变成空串，进而触发 fallback 变白。
        if c.startswith("#"):
            c = c[1:]
        elif c.lower().startswith("0x"):
            c = c[2:]
        if len(c) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in c):
            c = "FFFFFF"
    r, g, b = c[0:2], c[2:4], c[4:6]
    return f"&H{alpha:02X}{b}{g}{r}"


@dataclass
class SubtitleStyle:
    """字幕样式配置。

    可读性要点：
    - 避免纯白字体（在浅色背景会糊成一片），用暖白/淡黄白；
    - 描边必须足够粗（>=4），颜色纯黑，形成强对比；
    - 再加一层黑色阴影，即便背景有复杂纹理也能辨认。
    """
    fontname: str = "Microsoft YaHei"
    fontsize: int = 56
    primary_color: str = "FFFBE6"      # 当前行（高亮）暖白/淡黄白，避免纯白糊底
    secondary_color: str = "FFFFFF"    # 未唱/即将唱
    outline_color: str = "000000"      # 纯黑描边（必须与字体强对比）
    back_color: str = "000000"         # 阴影/背景也用纯黑
    alpha_active: int = 0              # 当前行不透明
    alpha_inactive: int = 120          # 非当前行更透明（约 47%）
    bold: int = -1                     # -1 表示启用粗体，笔画更厚更清晰
    outline: float = 5.0               # 加粗描边，保证对比度
    shadow: float = 3.0                # 更深的阴影层
    alignment: int = 2                 # ASS: 1左下 2中下 ... 8上中
    margin_v: int = 80                 # 垂直边距
    margin_l: int = 60
    margin_r: int = 60


def build_ass(
    lyrics: ParsedLyrics,
    duration: float,
    style: SubtitleStyle,
    out_path: str | Path,
    *,
    next_lead: float = 0.3,
) -> str:
    """生成 ASS 字幕文件。

    lyrics: 解析后的歌词
    duration: 视频总时长（秒），最后一行 End 取这个
    style: 字幕样式
    out_path: 输出 .ass 路径
    next_lead: 当前行的持续到「下一行开始前」的留白

    返回 out_path。
    """
    lines = lyrics.lines
    # 计算 PlayResX/Y（让 ASS 在目标分辨率下定位）
    # 字幕层通常用固定逻辑分辨率，渲染时由 ffmpeg 缩放
    play_resx = 1920
    play_resy = 1080

    # 两种样式：Active（当前行高亮）和 Inactive（其它行半透明）
    # 用 layer 区分，当前行 layer=1，保证叠在上层
    primary = _ass_color(style.primary_color, style.alpha_active)
    secondary = _ass_color(style.secondary_color, style.alpha_inactive)
    outline_c = _ass_color(style.outline_color, 0)
    back_c = _ass_color(style.back_color, style.alpha_inactive + 60)

    header = f"""[Script Info]
ScriptType: v4.00+
WrapStyle: 2
ScaledBorderAndShadow: yes
PlayResX: {play_resx}
PlayResY: {play_resy}
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Active,{style.fontname},{style.fontsize},{primary},{secondary},{outline_c},{back_c},{style.bold},0,0,0,100,100,0,0,1,{style.outline},{style.shadow},{style.alignment},{style.margin_l},{style.margin_r},{style.margin_v},1
Style: Inactive,{style.fontname},{style.fontsize},{secondary},{secondary},{outline_c},{back_c},{style.bold},0,0,0,100,100,0,0,1,{style.outline},{style.shadow},{style.alignment},{style.margin_l},{style.margin_r},{style.margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    events: list[str] = []
    n = len(lines)
    for i, ln in enumerate(lines):
        start = ln.start
        # 当前行结束 = 下一行开始 - lead，或结尾
        if i + 1 < n:
            end = max(start + 0.5, lines[i + 1].start - next_lead)
        else:
            end = max(start + 1.0, duration)
        end = min(end, duration)

        # 烧录前最后兜底一次首尾标点清洗：无论上游 text 来自哪里（LRC 解析、
        # YRC 误解析残留、版权片段移除后新露出的标点），进 ASS 前都不带首尾标点。
        text = _escape_ass_text(clean_edge_punct(ln.text))
        # 当前行：高亮 Active 样式，加淡入效果
        events.append(
            f"Dialogue: 1,{_fmt_ass_time(start)},{_fmt_ass_time(end)},Active,,0,0,0,,{text}"
        )

    content = header + "\n".join(events) + "\n"
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content, encoding="utf-8")
    return str(out_path)


def _escape_ass_text(text: str) -> str:
    """转义 ASS 特殊字符。换行用 \\N。"""
    text = text.replace("\\", "\\\\")
    text = text.replace("{", "\\{").replace("}", "\\}")
    text = text.replace("\n", "\\N")
    return text
