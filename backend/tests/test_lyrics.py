"""歌词解析与 ASS 生成测试。"""
import pytest

from app.services.render.lyrics import parse_lrc, clean_edge_punct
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


def test_clean_edge_punct_strips_leading_and_trailing():
    """clean_edge_punct 去首尾标点，保留句中标点。"""
    # 行首逗号（用户报告的最常见情况）
    assert clean_edge_punct("，然后我开始唱") == "然后我开始唱"
    # 行尾逗号（如 data/audio/无人之岛（深情版）.lrc 的「去无人岛旅行，」）
    assert clean_edge_punct("去无人岛旅行，") == "去无人岛旅行"
    # 句首句尾混合
    assert clean_edge_punct("。句首句尾都有标点。") == "句首句尾都有标点"
    # 半角逗号
    assert clean_edge_punct(",then I sing") == "then I sing"
    # 全角空格前导
    assert clean_edge_punct("\u3000\u3000前导全角空格") == "前导全角空格"
    # 清洗后露出新的首尾标点（收敛循环）
    assert clean_edge_punct("，。“收敛”。，") == "收敛"
    # 句中标点必须保留
    assert clean_edge_punct("第一句，第二句，第三句") == "第一句，第二句，第三句"
    # 纯标点 → 空
    assert clean_edge_punct("，，，") == ""
    # 空字符串安全
    assert clean_edge_punct("") == ""


def test_build_ass_cleans_edge_punct(tmp_path):
    """build_ass 烧录前兜底清洗：即使传入带首尾标点的 text，ASS 里也不应有。"""
    from app.services.render.lyrics import LyricLine, ParsedLyrics

    lyrics = ParsedLyrics(lines=[
        LyricLine(start=1.0, text="去无人岛旅行，"),      # 行尾逗号
        LyricLine(start=2.0, text="，我不会怪你的"),        # 行首逗号
        LyricLine(start=3.0, text="天空一望无际 是海洋的倒影，"),
    ])
    out = build_ass(
        lyrics, duration=10.0, style=SubtitleStyle(),
        out_path=tmp_path / "punct.ass",
    )
    content = open(out, encoding="utf-8").read()
    # 清洗后的干净文本应出现在 ASS 里
    assert "去无人岛旅行" in content
    assert "我不会怪你的" in content
    assert "天空一望无际 是海洋的倒影" in content
    # 行首/行尾的逗号不应出现在 Dialogue 文本里（句中逗号不受影响）
    # 检查 Dialogue 行文本段不含「旅行，」「，我不会」这类边界逗号
    for line in content.splitlines():
        if line.startswith("Dialogue:"):
            # Dialogue 文本是最后一个逗号分隔字段之后的部分
            text_part = line.split(",,", 1)[-1]
            assert not text_part.startswith("，") and not text_part.startswith(",")
            assert not text_part.endswith("，") and not text_part.endswith(",")


# ---------- 日语支持：shift_jis 编码回退 ----------

def test_parse_lrc_file_shift_jis(tmp_path):
    """Shift-JIS 编码的日语 LRC 应正确解码（日语 LRC 常见编码）。"""
    from app.services.render.lyrics import parse_lrc_file

    lrc = "[ti:テスト曲]\n[00:01.00]さくらさくら\n[00:03.00]野山も森も\n"
    f = tmp_path / "jp.lrc"
    f.write_bytes(lrc.encode("shift_jis"))

    p = parse_lrc_file(str(f))
    assert p.title == "テスト曲"
    assert p.lines[0].text == "さくらさくら"
    assert p.lines[1].text == "野山も森も"


def test_parse_lrc_file_gbk_still_works(tmp_path):
    """中文 GBK 编码 LRC 不应被 shift_jis 抢先误解码成乱码假名。"""
    from app.services.render.lyrics import parse_lrc_file

    lrc = "[ti:测试歌曲]\n[00:01.00]第一行歌词\n[00:03.50]第二行歌词\n"
    f = tmp_path / "cn.lrc"
    f.write_bytes(lrc.encode("gbk"))

    p = parse_lrc_file(str(f))
    assert p.title == "测试歌曲"
    assert p.lines[0].text == "第一行歌词"


def test_parse_lrc_file_utf8_japanese(tmp_path):
    """UTF-8 日语 LRC 优先按 utf-8 解码（不经过 shift_jis 分支）。"""
    from app.services.render.lyrics import parse_lrc_file

    lrc = "[ti:テスト曲]\n[00:01.00]君の名は\n"
    f = tmp_path / "jp_utf8.lrc"
    f.write_text(lrc, encoding="utf-8")

    p = parse_lrc_file(str(f))
    assert p.lines[0].text == "君の名は"
