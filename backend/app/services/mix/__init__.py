"""混排服务：规则引擎 + 拼接引擎。"""
from app.services.mix.auto_selector import AutoSelection, auto_select
from app.services.mix.concat import ConcatResult, concat_clips
from app.services.mix.intro_builder import build_intro
from app.services.mix.name_generator import NameSuggestion, generate_mix_name
from app.services.mix.mixer import (
    T_FADE,
    T_NONE,
    T_XFADE,
    MixRule,
    SelectedClip,
    select_clips,
    total_duration,
)

__all__ = [
    "MixRule",
    "SelectedClip",
    "select_clips",
    "total_duration",
    "concat_clips",
    "ConcatResult",
    "build_intro",
    "NameSuggestion",
    "generate_mix_name",
    "AutoSelection",
    "auto_select",
    "T_NONE",
    "T_FADE",
    "T_XFADE",
]
