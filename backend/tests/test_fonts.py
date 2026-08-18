"""字体解析与语言检测测试。"""
from pathlib import Path

from app.core.config import settings
from app.services.render.compose import style_from_layout
from app.services.render.fonts import contains_kana, font_file_for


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
