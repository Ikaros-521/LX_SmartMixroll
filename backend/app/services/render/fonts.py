"""字体家族解析与语言检测。

项目自带字体（backend/data/fonts/，均为 SIL OFL 1.1 免费可商用）：
- FlyFlowerSong（飞花宋体）：默认中文字体，覆盖简体汉字（也含假名字形）
- Noto Serif JP（思源宋体日文版）：日语字体，覆盖平/片假名与日文汉字，
  但不含简体特有字（如「烦/乐」），飞花宋体也不含日式汉字（如「紅蓮華」）
  ——因此中日混合文本需要逐字形回退（split_font_runs），
  语言检测必须依据假名而非汉字（中文不含假名，日语一定含假名）。
"""
from __future__ import annotations

import re
from functools import lru_cache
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


@lru_cache(maxsize=4)
def _font_cmap(path_str: str) -> frozenset[int]:
    """读取字体文件的 cmap（码点集合）。读取失败返回空集（视作无字形）。"""
    try:
        from fontTools.ttLib import TTFont

        font = TTFont(path_str, lazy=True)
        try:
            cmap = font.getBestCmap()
            return frozenset(cmap.keys()) if cmap else frozenset()
        finally:
            font.close()
    except Exception:  # noqa: BLE001
        return frozenset()


def split_font_runs(text: str | None) -> list[tuple[str, str]]:
    """把文本按字形覆盖切分为 [(文本段, 字体 family), ...]。

    供 PIL 等无自动回退的渲染器使用：两个字库各自都有对方缺失的字形
    （飞花宋体缺「紅蓮華」等日式汉字，Noto Serif JP 缺「烦/乐」等简体字），
    单一字体无法覆盖中日混合文本。

    规则（逐字符判定后合并相邻同字体段）：
    - 优先字体：文本含假名 → 日语（JP），否则 → 中文（CN）。
      含假名的文本里共用汉字按日式字形渲染更协调；纯汉字日语标题
      （如「紅蓮華」）虽判为 CN，但缺的字形会逐字回退到 JP。
    - 字符在优先字体中不存在、但在另一字体中存在 → 用另一字体。
    - 两个字体都缺（如生僻字/emoji）→ 归优先字体，维持原有兜底行为。
    """
    if not text:
        return []

    jp_path = settings.fonts_dir / settings.JP_FONT_FILE
    cn_path = settings.fonts_dir / settings.DEFAULT_FONT_FILE
    # 文件缺失时 cmap 为空集 → 所有字符自然落到另一字体/优先字体
    jp_cmap = _font_cmap(str(jp_path)) if jp_path.exists() else frozenset()
    cn_cmap = _font_cmap(str(cn_path)) if cn_path.exists() else frozenset()
    prefer_jp = contains_kana(text)

    runs: list[list] = []  # [[seg, family], ...]，便于合并相邻段
    for ch in text:
        cp = ord(ch)
        in_jp, in_cn = cp in jp_cmap, cp in cn_cmap
        if prefer_jp:
            fam = settings.JP_FONT_FAMILY if (in_jp or not in_cn) else settings.DEFAULT_FONT_FAMILY
        else:
            fam = settings.DEFAULT_FONT_FAMILY if (in_cn or not in_jp) else settings.JP_FONT_FAMILY
        if runs and runs[-1][1] == fam:
            runs[-1][0] += ch
        else:
            runs.append([ch, fam])
    return [(seg, fam) for seg, fam in runs]
