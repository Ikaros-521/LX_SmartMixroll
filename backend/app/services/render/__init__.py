"""渲染服务：歌词解析、ASS 构建、壁纸处理、合成管线、硬件加速。"""
from app.services.render.ass_builder import SubtitleStyle, build_ass
from app.services.render.compose import ComposeInput, ComposeResult, compose_clip
from app.services.render.ffmpeg_args import (
    audio_encode_args,
    hwaccel_decode_args,
    video_encode_args,
)
from app.services.render.hwaccel import EncoderInfo, detect_encoder, get_encoder
from app.services.render.lyrics import LyricLine, ParsedLyrics, parse_lrc, parse_lrc_file
from app.services.render.wallpaper import prepare_background, RESOLUTIONS

__all__ = [
    "parse_lrc",
    "parse_lrc_file",
    "ParsedLyrics",
    "LyricLine",
    "SubtitleStyle",
    "build_ass",
    "prepare_background",
    "RESOLUTIONS",
    "ComposeInput",
    "ComposeResult",
    "compose_clip",
    "detect_encoder",
    "get_encoder",
    "EncoderInfo",
    "video_encode_args",
    "audio_encode_args",
    "hwaccel_decode_args",
]
