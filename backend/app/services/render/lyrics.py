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

# ---------- 歌词文本清洗 ----------
# 版权/免责声明关键词：括号内出现则移除整个括号片段；整行命中则丢弃该行。
# 用完整短语而非单字（如「版权所有」而非「版权」），避免误伤正文歌词。
_COPYRIGHT_KEYWORDS = (
    "版权所有", "未经许可", "请勿使用", "请勿用于",
    "不得复制", "不得翻录", "翻录必究", "禁止翻唱",
    "未经授权", "仅供试听", "保留所有权利",
    "copyright", "all rights reserved",
)

# 匹配括号（中/英文/方括号）内含版权关键词的片段，整段移除
_RE_COPYRIGHT_BRACKET = re.compile(
    r"[（(【\[]"
    r"[^()（）【】\[\]{}]*?"
    r"(?:" + "|".join(re.escape(k) for k in _COPYRIGHT_KEYWORDS) + r")"
    r"[^()（）【】\[\]{}]*?"
    r"[）)】\]]",
    re.IGNORECASE,
)

# 需要从单行歌词首尾去掉的标点（中文 + 英文）+ 空白
_EDGE_PUNCT = (
    "，。、；：！？"             # 中文标点
    "“”‘’「」『』"               # 中英文引号
    "（）《》〈〉【】〔〕［］"     # 中文括号、书名号
    "…—～·•．"                   # 省略号、破折号、间隔号等
    ",.;:!?'\""                   # 英文标点
    "()[]{}<>"                    # 英文括号
    "-–—~"                        # 连字符 / 破折号
    " \t\u3000"                   # 半角/全角空白与制表符
)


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


def _strip_edge_punct(text: str) -> str:
    """去掉单行歌词首尾的标点符号。

    只作用于首尾，句中标点保持原样。配合字幕显示更干净（每行结尾不带句号、
    行首不带前引号/左括号等）。
    """
    return text.strip(_EDGE_PUNCT)


def _is_copyright_line(text: str) -> bool:
    """整行是否为版权/免责声明（整行丢弃，不显示）。"""
    low = text.lower()
    return any(kw.lower() in low for kw in _COPYRIGHT_KEYWORDS)


def _clean_lyric_text(text: str) -> str:
    """清洗一行歌词文本（已是去时间戳后的纯文本）。

    1. 移除行内括起来的版权片段，如「继续（版权所有未经许可请勿使用）前行」
    2. 去掉单行首尾标点
    """
    # 1. 移除括起来的版权片段
    text = _RE_COPYRIGHT_BRACKET.sub("", text)
    # 2. 去掉首尾标点（清洗后可能露出新的首尾标点，循环收敛即可）
    prev = None
    while prev != text:
        prev = text
        text = _strip_edge_punct(text)
    return text


def clean_edge_punct(text: str) -> str:
    """去掉一行歌词首尾的标点（公开接口，供字幕烧录前兜底使用）。

    与 `_clean_lyric_text` 的区别：本函数只做边界标点剥离（含版权片段
    移除后可能新露出的边界标点的收敛），不做版权片段本身的移除——版权
    片段移除应在解析阶段完成。这里作为字幕生成前的最后一道防线，确保
    无论上游 text 来自哪里，烧进 ASS 的字幕行都不会带首尾标点。
    """
    if not text:
        return text
    prev = None
    while prev != text:
        prev = text
        text = _strip_edge_punct(text)
    return text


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

        # 清洗：移除行内版权片段 + 去首尾标点；整行是版权声明则丢弃
        text = _clean_lyric_text(text)
        if not text or _is_copyright_line(text):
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
    """从文件读取并解析 LRC。自动尝试 utf-8 / shift_jis / gbk。"""
    import os

    from app.services.render.fonts import contains_kana

    if not os.path.exists(path):
        return ParsedLyrics(lines=[])

    for enc in (encoding, "utf-8-sig", "utf-8"):
        try:
            with open(path, "r", encoding=enc) as f:
                content = f.read()
            return parse_lrc(content)
        except UnicodeDecodeError:
            continue

    # shift_jis 与 gbk 双字节区高度重叠，直接按顺序解码容易互相解出乱码：
    # shift_jis 解码成功且确实含假名才认定为日语文本，否则继续尝试 gbk。
    try:
        with open(path, "r", encoding="shift_jis") as f:
            content = f.read()
        if contains_kana(content):
            return parse_lrc(content)
    except (UnicodeDecodeError, OSError):
        pass

    for enc in ("gbk", "gb18030"):
        try:
            with open(path, "r", encoding=enc) as f:
                content = f.read()
            return parse_lrc(content)
        except UnicodeDecodeError:
            continue
    logger.warning("无法解码歌词文件 %s，已用 errors=ignore 兜底", path)
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return parse_lrc(f.read())
