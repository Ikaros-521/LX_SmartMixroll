"""歌词解析与 ASS 生成测试。"""
import pytest

from app.services.render.lyrics import parse_lrc
from app.services.render.ass_builder import SubtitleStyle, build_ass, _fmt_ass_time


SAMPLE_LRC = """[ti:测试歌曲]
[ar:测试歌手]
[00:01.23]第一行歌词
[00:03.50]第二行歌词
[00:05.00]第三行歌词
[00:05.00]第三行歌词
"""


def test_parse_lrc_basic():
    p = parse_lrc(SAMPLE_LRC)
    assert p.title == "测试歌曲"
    assert p.artist == "测试歌手"
    assert len(p.lines) == 3  # 第 4 行重复被去重
    assert p.lines[0].start == pytest.approx(1.23)
    assert p.lines[1].start == pytest.approx(3.50)
    assert p.lines[2].text == "第三行歌词"


def test_parse_lrc_empty():
    p = parse_lrc("")
    assert p.empty
    assert p.lines == []


def test_parse_lrc_multi_timestamp():
    # 一行多个时间戳共享歌词
    p = parse_lrc("[00:01.00][00:05.00]副歌")
    assert len(p.lines) == 2
    assert p.lines[0].start == 1.0
    assert p.lines[1].start == 5.0
    assert p.lines[0].text == "副歌"


def test_parse_lrc_strip_edge_punct():
    # 单行首尾标点应被去掉，句中标点保留
    p = parse_lrc("[00:01.00]第一句歌词，第二句歌词。")
    assert p.lines[0].text == "第一句歌词，第二句歌词"

    # 行首前引号 / 行尾后引号
    p = parse_lrc("[00:02.00]“爱真的需要勇气”")
    assert p.lines[0].text == "爱真的需要勇气"

    # 行首左括号 / 行尾右括号
    p = parse_lrc("[00:03.00]（间奏）")
    assert p.lines[0].text == "间奏"


def test_parse_lrc_remove_inline_copyright_bracket():
    # 行内括起来的版权片段应被移除，保留其余文本
    p = parse_lrc("[00:01.00]副歌（版权所有未经许可请勿使用）继续唱")
    assert p.lines[0].text == "副歌继续唱"

    # 英文括号同样处理
    p = parse_lrc("[00:02.00]hello(copyright all rights reserved)world")
    assert p.lines[0].text == "helloworld"


def test_parse_lrc_drop_full_copyright_line():
    # 整行就是版权声明 → 丢弃，不显示
    lrc = (
        "[00:01.00]正常歌词\n"
        "[00:02.00]版权所有 未经许可 请勿使用\n"
        "[00:03.00]也是正常歌词\n"
    )
    p = parse_lrc(lrc)
    assert [ln.text for ln in p.lines] == ["正常歌词", "也是正常歌词"]


def test_fmt_ass_time():
    assert _fmt_ass_time(0) == "0:00:00.00"
    assert _fmt_ass_time(1.23) == "0:00:01.23"
    assert _fmt_ass_time(65.5) == "0:01:05.50"
    assert _fmt_ass_time(3661.99) == "1:01:01.99"


def test_build_ass(tmp_path):
    p = parse_lrc(SAMPLE_LRC)
    out = build_ass(
        p, duration=10.0, style=SubtitleStyle(),
        out_path=tmp_path / "test.ass",
    )
    content = open(out, encoding="utf-8").read()
    assert "[Script Info]" in content
    assert "Style: Active" in content
    assert "Style: Inactive" in content
    assert "Dialogue:" in content
    assert "第一行歌词" in content
    # 应有 3 个 Dialogue 行（去重后）
    assert content.count("Dialogue:") == 3


def test_build_ass_empty_lyrics(tmp_path):
    """无歌词也应能生成合法 ASS。"""
    p = parse_lrc("")
    out = build_ass(
        p, duration=10.0, style=SubtitleStyle(),
        out_path=tmp_path / "empty.ass",
    )
    content = open(out, encoding="utf-8").read()
    assert "[Script Info]" in content
    assert "Dialogue:" not in content
