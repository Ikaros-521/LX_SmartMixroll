"""字体家族解析与语言检测。

项目自带字体（backend/data/fonts/，均为 SIL OFL 1.1 免费可商用）：
- FlyFlowerSong（飞花宋体）：默认中文字体，覆盖简体汉字
- Noto Serif JP（思源宋体日文版）：日语字体，覆盖平/片假名与日文汉字，
  但不含简体特有字（如「们/说/这」）——因此语言检测必须依据假名而非汉字，
  否则中文歌词会被误判为日语而切到缺字的 JP 字体。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.core.config import settings

# 平假名 U+3040-309F + 片假名 U+30A0-30FF（含长音符ー；不含汉字）
_RE_KANA = re.compile(r"[\u3040-\u309F\u30A0-\u30FF]")


def contains_kana(text: str | None) -> bool:
    """文本是否含假名（平/片）。日语判定的可靠依据：中文不含假名，
    而日语一定含假名（纯汉字歌词极罕见，按不含处理）。"""
    if not text:
        return False
    return bool(_RE_KANA.search(text))


def font_file_for(family: str | None) -> Path:
    """字体 family → 自带字体文件路径。

    已知 family 命中对应文件；未知 family 或文件缺失时回退默认中文字体，
    保证 drawtext / PIL 永远拿到一个存在的字体文件。
    """
    fam = (family or "").strip()
    if fam == settings.JP_FONT_FAMILY:
        p = settings.fonts_dir / settings.JP_FONT_FILE
        if p.exists():
            return p
    return settings.fonts_dir / settings.DEFAULT_FONT_FILE
