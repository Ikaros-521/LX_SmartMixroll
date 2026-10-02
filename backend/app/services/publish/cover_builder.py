"""封面图生成：把混排用到的单曲视频截图拼成大封面。

流程：
  1. 用 ffmpeg 截每个 clip 的第 1 秒一帧（避开纯黑淡入帧）→ 临时 jpg
  2. 按片段数量选固定网格排版（横屏 / 竖屏 / 4:3 各一套）
  3. Pillow 逐格 scale+crop 填满，再在每格画文字（飞花宋体 + 描边阴影）：
     label_mode="title_artist"（默认）画两行——歌名大字在上、歌手小字在下；
     label_mode="title" 只画歌名单行。
  4. 同时产出横屏(1920×1080, B站)、竖屏(1080×1920, 抖音)、4:3(1440×1080, B站首页)三个版本

网格排版表按「固定数量固定排版」约定，不在表内的数量向上取最近网格，
多余的格子用深色背景 + 项目名填充。
"""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.core.config import media_subdir
from app.core.logging import get_logger
from app.models import Clip, MixProject, Song
from app.services.render.fonts import font_file_for, split_font_runs
from app.tasks.ffmpeg import run_ffmpeg

logger = get_logger(__name__)

# 封面输出尺寸（与视频分辨率一致）
COVER_SIZE = {
    "landscape": (1920, 1080),   # 横屏 16:9，适合 B站
    "portrait": (1080, 1920),    # 竖屏 9:16，适合 抖音
    "ratio_4_3": (1440, 1080),   # 4:3 比例，适合 B站首页推荐
}

# 网格排版表：(行, 列)，按数量查；不在表内的向上取最近总数
# 横屏：宽 > 高，倾向「多列少行」
GRID_LANDSCAPE: dict[int, tuple[int, int]] = {
    1: (1, 1), 2: (1, 2), 3: (1, 3), 4: (2, 2), 6: (2, 3), 9: (3, 3),
    12: (3, 4), 16: (4, 4),
}
# 竖屏：高 > 宽，倾向「多行少列」
GRID_PORTRAIT: dict[int, tuple[int, int]] = {
    1: (1, 1), 2: (2, 1), 3: (3, 1), 4: (2, 2), 6: (3, 2), 9: (3, 3),
    12: (4, 3), 16: (4, 4),
}

# 4:3 比例：宽高比较均衡，适中列数
GRID_4_3: dict[int, tuple[int, int]] = {
    1: (1, 1), 2: (1, 2), 3: (1, 3), 4: (2, 2), 6: (2, 3), 9: (3, 3),
    12: (3, 4), 16: (4, 4),
}

# 取帧时间点（秒）。用 1 秒而非 0，避开纯黑淡入帧
SHOT_AT_SEC = 1.0

# 每格文字模式：title_artist = 歌名+歌手（默认，歌手小字第二行）；title = 仅歌名
COVER_LABEL_MODES = ("title_artist", "title")
DEFAULT_LABEL_MODE = "title_artist"

BG_COLOR = (18, 18, 22)        # 空格背景色（深灰）
GAP = 6                         # 格子之间间隙像素
PADDING = 0                     # 整体边距（封面通常要满铺，故为 0）


@dataclass
class CoverResult:
    success: bool
    landscape_path: Optional[str] = None
    portrait_path: Optional[str] = None
    ratio_4_3_path: Optional[str] = None
    error: Optional[str] = None


def _pick_grid(n: int, table: dict[int, tuple[int, int]]) -> tuple[int, int]:
    """根据片段数量 n 选网格 (rows, cols)。

    优先精确匹配；否则向上取最近的总格数 >= n 的项。
    """
    if n <= 0:
        return (1, 1)
    if n in table:
        return table[n]
    # 向上取最近的 grid key
    bigger = [k for k in table if k >= n]
    if bigger:
        return table[min(bigger)]
    # 超过表里最大值，退化成最接近 n 的近平方网格
    import math
    cols = math.ceil(math.sqrt(n))
    rows = math.ceil(n / cols)
    return (rows, cols)


def _shot_at(clip_path: str, out_path: Path) -> bool:
    """同步用 ffmpeg 截取指定帧（在 to_thread 里调用）。"""
    # 同步版本见 _shot_at_async；这里保留作为占位
    raise NotImplementedError


async def _shot_at_async(
    clip_path: str, out_path: Path, label: str
) -> bool:
    """用 ffmpeg 截取 clip 第 SHOT_AT_SEC 秒一帧为 jpg。

    返回是否成功（文件存在即视为成功）。
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    res = await run_ffmpeg(
        [
            "-ss", f"{SHOT_AT_SEC}",
            "-i", str(clip_path),
            "-frames:v", "1",
            "-q:v", "2",            # 高质量 jpg
            "-y",
            str(out_path),
        ],
        label=f"cover-shot-{label}",
    )
    return res.success and out_path.exists()


def _draw_runs_with_outline(
    draw: ImageDraw.ImageDraw,
    xy_center: tuple[float, float],
    sized_runs: list[tuple[str, ImageFont.FreeTypeFont, float]],
    fill: tuple[int, int, int] = (255, 255, 255),
    outline: tuple[int, int, int] = (0, 0, 0),
    outline_width: int = 4,
    bold_width: int = 0,
) -> None:
    """居中绘制带描边的分段文字（八方向描边 + 逐段从左到右拼接）。

    每段可能来自不同字体（中日混合字形回退），水平坐标按各段实测宽度
    顺序拼接，垂直用 anchor="lm" 对齐中线。
    bold_width > 0 时主文字用同色 stroke 加粗（字体无粗体字重的伪粗方案），
    黑色外描边同步扩张，保证白色字形外的黑边不被吞掉。
    """
    if not sized_runs:
        return
    cx, cy = xy_center
    total_w = sum(w for _, _, w in sized_runs)
    x0 = cx - total_w / 2

    # 八方向描边
    ox = [-1, 1, 0, 0, -1, 1, -1, 1]
    oy = [0, 0, -1, 1, -1, -1, 1, 1]
    for dx, dy in zip(ox, oy):
        x = x0
        for seg, font, w in sized_runs:
            draw.text(
                (x + dx * outline_width, cy + dy * outline_width),
                seg, font=font, fill=outline, anchor="lm",
                stroke_width=bold_width, stroke_fill=outline,
            )
            x += w
    # 主文字（同色 stroke → 视觉加粗）
    x = x0
    for seg, font, w in sized_runs:
        draw.text(
            (x, cy), seg, font=font, fill=fill, anchor="lm",
            stroke_width=bold_width, stroke_fill=fill,
        )
        x += w


def _fit_runs_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_w: int,
    max_h: int,
    max_size: int,
) -> list[tuple[str, ImageFont.FreeTypeFont, float]]:
    """按字形覆盖切分文本并二分查找字号，让整段宽高都不超限。

    返回 [(文本段, 字体, 段宽), ...]；中日混合标题（如「うっせぇわ/烦死了」）
    与纯汉字日语标题（如「紅蓮華」）由此保证每个字形都有字体可渲染。
    字体全挂时回退 PIL 默认字体（整段）。
    """
    runs = split_font_runs(text)
    if not runs:
        return []

    def sized(size: int) -> tuple[float, int, list] | None:
        out: list = []
        total_w, max_hh = 0.0, 0
        for seg, family in runs:
            try:
                f = ImageFont.truetype(str(font_file_for(family)), size)
            except Exception:  # noqa: BLE001
                return None
            w = draw.textlength(seg, font=f)
            total_w += w
            bbox = draw.textbbox((0, 0), seg, font=f)
            max_hh = max(max_hh, bbox[3] - bbox[1])
            out.append((seg, f, w))
        return total_w, max_hh, out

    lo, hi, best = 12, max_size, None
    while lo <= hi:
        mid = (lo + hi) // 2
        res = sized(mid)
        if res is None:
            return [(text, ImageFont.load_default(), draw.textlength(text, font=ImageFont.load_default()))]
        total_w, seg_h, out = res
        if total_w <= max_w and seg_h <= max_h:
            best = out
            lo = mid + 1
        else:
            hi = mid - 1
    if best is None:
        # 最小字号仍放不下：用最小字号渲染（与旧 _fit_font 行为一致）
        res = sized(12)
        best = res[2] if res else [
            (text, ImageFont.load_default(), draw.textlength(text, font=ImageFont.load_default()))
        ]
    return best


def _truncate(text: str, max_chars: int = 8) -> str:
    """歌名过长则截断，避免盖满格子。"""
    if not text:
        return ""
    text = text.strip()
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "…"


def _runs_line_height(draw: ImageDraw.ImageDraw, sized_runs: list) -> int:
    """取分段文字的实际最大墨高（textbbox 高度），用于多行排版。"""
    h = 0
    for seg, font, _w in sized_runs:
        bbox = draw.textbbox((0, 0), seg, font=font)
        h = max(h, bbox[3] - bbox[1])
    return h


def _paste_cell(
    canvas: Image.Image,
    photo: Image.Image,
    cell_box: tuple[int, int, int, int],   # (x0, y0, x1, y1)
    title: str,
    artist: str = "",
    label_mode: str = DEFAULT_LABEL_MODE,
) -> None:
    """把一张截图 scale+crop 填进 cell_box，再画歌名/歌手（按文字语言选字体）。

    label_mode="title_artist" 且有歌手时画两行：歌名大字在上、歌手小字在下，
    两行整体垂直居中；否则只画歌名单行（与旧版一致）。
    """
    x0, y0, x1, y1 = cell_box
    cw, ch = x1 - x0, y1 - y0
    if cw <= 1 or ch <= 1:
        return

    # scale + crop：保持比例填满格子（cover 模式）
    src_w, src_h = photo.size
    if src_w <= 0 or src_h <= 0:
        return
    scale = max(cw / src_w, ch / src_h)
    new_w, new_h = int(round(src_w * scale)), int(round(src_h * scale))
    resized = photo.resize((new_w, new_h), Image.LANCZOS)
    # 居中裁剪
    left = (new_w - cw) // 2
    top = (new_h - ch) // 2
    cropped = resized.crop((left, top, left + cw, top + ch))
    canvas.paste(cropped, (x0, y0))

    title = _truncate(title)
    artist = _truncate(artist, 10)
    if not title and not artist:
        return
    cx = x0 + cw // 2
    cy = y0 + ch // 2
    draw = ImageDraw.Draw(canvas)

    if label_mode == "title_artist" and artist and title:
        # 两行：歌名（大字）+ 歌手（小字），整体垂直居中
        t_runs = _fit_runs_font(
            draw, title, int(cw * 0.9), int(ch * 0.4), max_size=max(24, int(ch * 0.4))
        )
        a_runs = _fit_runs_font(
            draw, artist, int(cw * 0.62), int(ch * 0.16), max_size=max(14, int(ch * 0.16))
        )
        t_h = _runs_line_height(draw, t_runs)
        a_h = _runs_line_height(draw, a_runs)
        gap = max(2, int(ch * 0.02))
        top_y = cy - (t_h + gap + a_h) / 2
        _draw_runs_with_outline(
            draw, (cx, top_y + t_h / 2), t_runs,
            outline_width=6, bold_width=2,
        )
        _draw_runs_with_outline(
            draw, (cx, top_y + t_h + gap + a_h / 2), a_runs,
            fill=(230, 230, 230), outline_width=4, bold_width=0,
        )
        return

    # 单行：仅歌名（title 模式，或没有歌手信息时兜底）
    main = title or artist
    sized_runs = _fit_runs_font(
        draw, main, int(cw * 0.9), int(ch * 0.5), max_size=max(24, ch // 2)
    )
    _draw_runs_with_outline(
        draw, (cx, cy), sized_runs,
        outline_width=6, bold_width=2,
    )


def _build_cover(
    shots: list[Path],
    titles: list[str],
    artists: list[str],
    orientation: str,
    project_name: str,
    out_path: Path,
    label_mode: str = DEFAULT_LABEL_MODE,
) -> None:
    """用 Pillow 合成单张封面（同步实现，放 to_thread 里跑）。"""
    if orientation == "landscape":
        table = GRID_LANDSCAPE
    elif orientation == "portrait":
        table = GRID_PORTRAIT
    elif orientation == "ratio_4_3":
        table = GRID_4_3
    else:
        table = GRID_LANDSCAPE  # 默认回退为横屏
    w, h = COVER_SIZE[orientation]
    n = len(shots)
    rows, cols = _pick_grid(n, table)

    # 计算每个格子尺寸（含间隙）
    gap = GAP if (rows > 1 or cols > 1) else 0
    cell_w = (w - gap * (cols - 1)) // cols
    cell_h = (h - gap * (rows - 1)) // rows

    canvas = Image.new("RGB", (w, h), BG_COLOR)

    idx = 0
    for r in range(rows):
        for c in range(cols):
            x0 = c * (cell_w + gap)
            y0 = r * (cell_h + gap)
            x1, y1 = x0 + cell_w, y0 + cell_h
            cell_box = (x0, y0, x1, y1)

            if idx < n:
                # 正常格子：贴截图 + 歌名
                try:
                    photo = Image.open(shots[idx]).convert("RGB")
                except Exception as e:  # noqa: BLE001
                    logger.warning("打开截图失败 %s: %s", shots[idx], e)
                    photo = Image.new("RGB", (cell_w, cell_h), BG_COLOR)
                _paste_cell(
                    canvas, photo, cell_box,
                    titles[idx] if idx < len(titles) else "",
                    artists[idx] if idx < len(artists) else "",
                    label_mode,
                )
            else:
                # 空格：深色背景 + 项目名（小字居中）
                draw = ImageDraw.Draw(canvas)
                draw.rectangle(cell_box, fill=BG_COLOR)
                if project_name:
                    cx = x0 + cell_w // 2
                    cy = y0 + cell_h // 2
                    sized_runs = _fit_runs_font(
                        draw, project_name,
                        int(cell_w * 0.7), int(cell_h * 0.2), max_size=max(18, cell_h // 5),
                    )
                    _draw_runs_with_outline(
                        draw, (cx, cy), sized_runs,
                        fill=(200, 200, 200), outline=(0, 0, 0), outline_width=3,
                        bold_width=1,
                    )
            idx += 1

    # 轻微锐化，让截图文字更清晰
    canvas = canvas.filter(ImageFilter.UnsharpMask(radius=1, percent=80, threshold=2))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(str(out_path), "JPEG", quality=92)


async def generate_covers(
    project: MixProject,
    clips: list[Clip],
    *,
    on_progress=None,
    label_mode: Optional[str] = None,
) -> CoverResult:
    """为一个混排项目生成横屏 + 竖屏 + 4:3 三版封面。

    project: 用来取 name 和封面文字模式（cover_label_mode）
    clips:   选中的 Clip 列表（需带 song 关系）
    on_progress: (p: 0~1, msg) 回调
    label_mode: "title_artist"/"title"，不传则用 project.cover_label_mode，再兜底默认
    """
    if label_mode not in COVER_LABEL_MODES:
        label_mode = getattr(project, "cover_label_mode", None) or DEFAULT_LABEL_MODE

    n = len(clips)
    if n == 0:
        return CoverResult(False, error="没有可用片段，无法生成封面")

    await _report(on_progress, 0.02, f"准备截取 {n} 个片段画面")

    # 1. 并发截图（限制并发避免一次性起太多 ffmpeg 子进程）
    cover_dir = media_subdir("outputs") / "covers"
    work_dir = cover_dir / f"_work_{project.id[:8]}_{uuid.uuid4().hex[:6]}"
    work_dir.mkdir(parents=True, exist_ok=True)

    sem = asyncio.Semaphore(4)
    shots: list[Optional[Path]] = [None] * n

    async def _shot(i: int, clip: Clip) -> None:
        async with sem:
            path = clip.path
            if not path:
                return
            out = work_dir / f"shot_{i:03d}.jpg"
            title_for_label = (clip.song.title if clip.song else f"clip{i}")[:12]
            ok = await _shot_at_async(path, out, title_for_label)
            if ok:
                shots[i] = out

    await asyncio.gather(*[_shot(i, c) for i, c in enumerate(clips)])
    await _report(on_progress, 0.5, "画面截取完成，开始拼图")

    # 过滤掉截图失败的，保持标题与截图对齐
    pairs: list[tuple[Path, str, str]] = []
    for i, clip in enumerate(clips):
        if shots[i] is not None:
            title = clip.song.title if clip.song else "未知歌曲"
            artist = (clip.song.artist or "") if clip.song else ""
            pairs.append((shots[i], title, artist))  # type: ignore[arg-type]

    if not pairs:
        return CoverResult(False, error="所有片段截图失败，无法生成封面")

    used_shots = [p for p, _, _ in pairs]
    used_titles = [t for _, t, _ in pairs]
    used_artists = [a for _, _, a in pairs]

    # 2. 合成三版封面（Pillow CPU 密集 → to_thread）
    uid = uuid.uuid4().hex[:6]
    name_base = _safe_name(project.name or "mix")[:20]
    landscape_path = cover_dir / f"{name_base}_cover_landscape_{uid}.jpg"
    portrait_path = cover_dir / f"{name_base}_cover_portrait_{uid}.jpg"
    ratio_4_3_path = cover_dir / f"{name_base}_cover_4_3_{uid}.jpg"

    try:
        await asyncio.to_thread(
            _build_cover, used_shots, used_titles, used_artists,
            "landscape", project.name or "", landscape_path, label_mode,
        )
        await _report(on_progress, 0.70, "横屏封面完成")
        await asyncio.to_thread(
            _build_cover, used_shots, used_titles, used_artists,
            "portrait", project.name or "", portrait_path, label_mode,
        )
        await _report(on_progress, 0.85, "竖屏封面完成")
        await asyncio.to_thread(
            _build_cover, used_shots, used_titles, used_artists,
            "ratio_4_3", project.name or "", ratio_4_3_path, label_mode,
        )
        await _report(on_progress, 0.95, "4:3封面完成")
    except Exception as e:  # noqa: BLE001
        logger.exception("生成封面失败")
        return CoverResult(False, error=f"{type(e).__name__}: {e}")

    # 3. 清理临时截图目录
    try:
        for f in work_dir.glob("*"):
            f.unlink(missing_ok=True)
        work_dir.rmdir()
    except Exception:  # noqa: BLE001
        pass

    await _report(on_progress, 1.0, "封面生成完成")
    return CoverResult(
        success=True,
        landscape_path=str(landscape_path),
        portrait_path=str(portrait_path),
        ratio_4_3_path=str(ratio_4_3_path),
    )


async def _report(on_progress, p: float, msg: str) -> None:
    if on_progress is not None:
        try:
            res = on_progress(p, msg)
            if asyncio.iscoroutine(res):
                await res
        except Exception:  # noqa: BLE001
            pass


def _safe_name(name: str) -> str:
    for ch in '<>:"/\\|?*':
        name = name.replace(ch, "_")
    return name
