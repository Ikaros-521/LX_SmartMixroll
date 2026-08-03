"""LRC 歌词解析。

支持标准 LRC（逐行时间戳）与增强版 ELRC（行内多时间戳，可选）。
不支持 YRC（逐字），阶段 4 再做。

LRC 示例:
    [ti:歌曲名]
    [ar:歌手]
    [00:01.23]第一行歌词
    [00:05.67]第二行歌词

输出 LyricLine 列表，时间单位秒。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from app.core.logging import get_logger

logger = get_logger(__name__)

# 元信息标签：[ti:xxx] [ar:xxx] [al:xxx] [by:xxx] [offset:xxx]
_RE_META = re.compile(r"\[(ti|ar|al|by|offset|length):(.*)\]")
# 行时间戳：[mm:ss.xx] 或 [mm:ss.xxx]，可能一行有多个
_RE_TIME = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")


@dataclass
class LyricLine:
    start: float          # 开始时间（秒）
    text: str             # 歌词文本

    def __repr__(self) -> str:
        return f"LyricLine({self.start:.2f}s, {self.text!r})"


@dataclass
class ParsedLyrics:
    lines: list[LyricLine]
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    offset: float = 0.0   # 全局时间偏移（秒）

    @property
    def empty(self) -> bool:
        return not self.lines


def _ts_to_sec(mm: str, ss: str, ms: str) -> float:
    """分:秒.毫秒 → 秒。"""
    sec = int(mm) * 60 + int(ss)
    # 毫秒可能是 2 位或 3 位，统一按十分之一/百分之一/千分之一处理：
    # 实际上 LRC 里 [00:01.23] 的 23 是百分秒（即 0.23s）。
    if len(ms) == 1:
        ms_val = int(ms) / 10
    elif len(ms) == 2:
        ms_val = int(ms) / 100
    else:
        ms_val = int(ms) / 1000
    return sec + ms_val


def parse_lrc(content: str) -> ParsedLyrics:
    """解析 LRC 字符串。"""
    result = ParsedLyrics(lines=[])
    if not content:
        return result

    # 先提取元信息
    for m in _RE_META.finditer(content):
        key, val = m.group(1), m.group(2).strip()
        if key == "ti":
            result.title = val
        elif key == "ar":
            result.artist = val
        elif key == "al":
            result.album = val
        elif key == "offset":
            try:
                # offset 单位毫秒，负值表示提前
                result.offset = -int(val) / 1000.0
            except ValueError:
                pass

    # 解析歌词行
    for line in content.splitlines():
        # 跳过空行和纯元信息行
        if not line.strip():
            continue
        if _RE_META.fullmatch(line.strip()):
            continue

        # 找出所有时间戳
        times = list(_RE_TIME.finditer(line))
        if not times:
            continue

        # 文本是去掉所有时间戳后的部分
        text = _RE_TIME.sub("", line).strip()
        if not text:
            continue

        # 一行可能有多个时间戳（共享同一句歌词）
        for tm in times:
            sec = _ts_to_sec(tm.group(1), tm.group(2), tm.group(3) or "0")
            sec += result.offset
            result.lines.append(LyricLine(start=max(0.0, sec), text=text))

    # 按时间排序
    result.lines.sort(key=lambda x: x.start)

    # 去重（相同时间+文本）
    seen: set[tuple[float, str]] = set()
    deduped: list[LyricLine] = []
    for ln in result.lines:
        key = (round(ln.start, 2), ln.text)
        if key not in seen:
            seen.add(key)
            deduped.append(ln)
    result.lines = deduped

    logger.debug("解析 LRC: %d 行歌词, title=%s", len(result.lines), result.title)
    return result


def parse_lrc_file(path: str, encoding: str = "utf-8") -> ParsedLyrics:
    """从文件读取并解析 LRC。自动尝试 utf-8 / gbk。"""
    import os

    if not os.path.exists(path):
        return ParsedLyrics(lines=[])

    for enc in (encoding, "utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            with open(path, "r", encoding=enc) as f:
                content = f.read()
            return parse_lrc(content)
        except UnicodeDecodeError:
            continue
    logger.warning("无法解码歌词文件 %s，已用 errors=ignore 兜底", path)
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return parse_lrc(f.read())
