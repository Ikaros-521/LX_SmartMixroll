"""字体解析与语言检测测试。"""
from pathlib import Path

from app.core.config import settings
from app.services.render.compose import style_from_layout
from app.services.render.fonts import contains_kana, font_file_for, split_font_runs


def test_contains_kana():
    # 平假名 / 片假名 / 长音符
    assert contains_kana("さくら")
    assert contains_kana("サクラ")
    assert contains_kana("ラブソング")
    assert contains_kana("歌詞がある")  # 汉字+假名混合
    # 中文（含汉字）不含假名 → 不是日语
    assert not contains_kana("我们的爱")
    assert not contains_kana("晴天")
    assert not contains_kana("爱真的需要勇气")
    assert not contains_kana("love story")
    # 空值安全
    assert not contains_kana("")
    assert not contains_kana(None)


def test_font_file_for():
    # 日语 family → 日语字体文件
    p = font_file_for(settings.JP_FONT_FAMILY)
    assert p.name == settings.JP_FONT_FILE
    assert p.exists()

    # 未知 family / 空 → 回退默认中文字体
    assert font_file_for(None).name == settings.DEFAULT_FONT_FILE
    assert font_file_for("").name == settings.DEFAULT_FONT_FILE
    assert font_file_for("不存在的字体").name == settings.DEFAULT_FONT_FILE
    assert font_file_for(settings.DEFAULT_FONT_FAMILY).name == settings.DEFAULT_FONT_FILE


def test_font_file_for_jp_font_bundled():
    """日语字体文件应已随项目附带（否则日语功能静默失效）。"""
    jp = Path(settings.fonts_dir) / settings.JP_FONT_FILE
    assert jp.exists(), f"缺少日语字体文件: {jp}"


def test_style_from_layout_font_lock():
    # 模板锁定字体（日语模板）→ font_explicit=True，不做语言回退
    style, explicit = style_from_layout(
        {"font": {"family": "Noto Serif JP"}}, "16:9"
    )
    assert explicit is True
    assert style.fontname == "Noto Serif JP"

    # 无 font 键（默认模板）→ 默认字体，允许自动回退
    style, explicit = style_from_layout({"16:9": {}}, "16:9")
    assert explicit is False
    assert style.fontname == settings.DEFAULT_FONT_FAMILY

    # 空/异常输入 → 默认样式
    style, explicit = style_from_layout(None, "9:16")
    assert explicit is False
    assert style.fontname == settings.DEFAULT_FONT_FAMILY
    style, explicit = style_from_layout({"font": "bad-type"}, "16:9")
    assert explicit is False


# ---------- 逐字形字体回退（split_font_runs） ----------

def test_split_font_runs_pure_kanji_jp_title():
    """纯汉字日语标题（无假名）：判为中文优先，但缺的日式字形逐字回退 JP。"""
    runs = split_font_runs("紅蓮華")
    # 紅蓮華三字均不在飞花宋体中 → 整段回退日语字体
    assert runs == [("紅蓮華", settings.JP_FONT_FAMILY)]


def test_split_font_runs_mixed_jp_cn():
    """中日混合标题：假名/日文汉字用 JP，简体特有字回退 CN。"""
    runs = split_font_runs("うっせぇわ/烦死了")
    # 烦 不在 JP 子集 → 必须落在中文字体段
    fan_runs = [(seg, fam) for seg, fam in runs if "烦" in seg]
    assert fan_runs and fan_runs[0][1] == settings.DEFAULT_FONT_FAMILY
    # 假名段必须是日语字体
    kana_runs = [(seg, fam) for seg, fam in runs if any("\u3040" <= c <= "\u30ff" for c in seg)]
    assert kana_runs and all(fam == settings.JP_FONT_FAMILY for _, fam in kana_runs)
    # 拼回原文（不丢字符）
    assert "".join(seg for seg, _ in runs) == "うっせぇわ/烦死了"


def test_split_font_runs_chinese_stays_cn():
    """纯中文：整段中文优先，不会误切日语。"""
    runs = split_font_runs("我们的爱")
    assert runs == [("我们的爱", settings.DEFAULT_FONT_FAMILY)]


def test_split_font_runs_kana_prefers_jp():
    """含假名：共用汉字（如「死」）也归 JP，保证日文字形一致。"""
    runs = split_font_runs("死ぬのがいいわ")
    assert all(fam == settings.JP_FONT_FAMILY for _, fam in runs)


def test_split_font_runs_empty():
    assert split_font_runs("") == []
    assert split_font_runs(None) == []
