"""混排拼接任务处理函数。"""
from __future__ import annotations

import datetime as dt
import json
import uuid
from pathlib import Path
from typing import Any

import asyncio
import sqlalchemy as sa

from app.core.config import media_subdir
from app.core.logging import get_logger
from app.db.session import db_session
from app.models import Clip, MixItem, MixProject, Song
from app.models.job import JOB_LLM_AUTO_MIX, JOB_RENDER_MIX
from app.services.mix import MixRule, build_intro, concat_clips, select_clips, total_duration
from app.services.mix.auto_selector import auto_select, fallback_title
from app.services.publish.cover_builder import generate_covers
from app.services.publish.info_generator import generate_publish_info
from app.tasks.task_manager import task_manager

logger = get_logger(__name__)


async def render_mix(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """混排并合成长视频。

    payload:
      - project_id: MixProject.id
    """
    project_id = payload["project_id"]
    logger.info("[render_mix %s] project=%s", job_id, project_id)

    # 标记项目进入 rendering
    async with db_session() as s:
        await s.execute(
            sa.update(MixProject).where(MixProject.id == project_id)
            .values(status="rendering", error=None)
        )
        await s.commit()

    try:
        result = await _do_render(job_id, project_id)
    except Exception as e:
        import traceback
        err = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
        logger.exception("[render_mix %s] 失败", job_id)
        async with db_session() as s:
            await s.execute(
                sa.update(MixProject).where(MixProject.id == project_id)
                .values(status="error", error=err[:1000])
            )
            await s.commit()
        raise

    # 更新项目
    async with db_session() as s:
        await s.execute(
            sa.update(MixProject).where(MixProject.id == project_id).values(
                status="ready",
                output_path=result["output_path"],
                total_duration=result["duration"],
                clip_count=result["clip_count"],
                error=None,
            )
        )
        await s.commit()

    return result


async def _do_render(job_id: str, project_id: str) -> dict[str, Any]:
    """实际混排逻辑。"""
    # 1. 读项目 + 规则
    async with db_session() as s:
        proj = await s.get(MixProject, project_id)
        if not proj:
            raise ValueError(f"项目不存在: {project_id}")
        rule_dict = json.loads(proj.rule_json) if proj.rule_json else {}
        rule = MixRule.from_dict(rule_dict)
        # 项目级 ratio 作为默认筛选 ratio
        if not rule.ratio:
            rule.ratio = proj.ratio

    await task_manager.update_progress(job_id, 0.05, "筛选片段")

    # 2. 选片
    async with db_session() as s:
        selected = await select_clips(s, rule, seed=hash(project_id) & 0xFFFFFFFF)

    if not selected:
        raise ValueError(
            "没有匹配的已就绪片段。请先在「曲库」导入歌曲并在「片段」合成（宽高比需与项目一致）。"
        )

    logger.info("[render_mix %s] 选中 %d 个片段", job_id, len(selected))
    await task_manager.update_progress(
        job_id, 0.1, f"选中 {len(selected)} 个片段"
    )

    # 3. 落 MixItem（先清旧）
    async with db_session() as s:
        await s.execute(
            sa.delete(MixItem).where(MixItem.project_id == project_id)
        )
        for sel in selected:
            s.add(MixItem(
                project_id=project_id,
                clip_id=sel.clip.id,
                order=sel.order,
                transition=sel.transition,
            ))
        await s.commit()

    # 4. 封面片头（默认模板要求：封面优先合成后作为视频前 2 秒片头）
    intro_path: str | None = None
    if rule.intro_cover:
        intro_path = await _build_intro_stage(job_id, project_id, proj, rule, selected)

    # 5. 拼接
    out_dir = media_subdir("outputs")
    name_base = (proj.name or "mix")[:20]
    for ch in '<>:"/\\|?*':
        name_base = name_base.replace(ch, "_")
    out_path = out_dir / f"{name_base}_{rule.ratio.replace(':', 'x')}_{uuid.uuid4().hex[:6]}.mp4"

    # 拼接回调会在 ffmpeg 子线程里跑，提前捕获主事件循环以安全调度协程。
    main_loop = asyncio.get_running_loop()
    # 有片头时：前 0~0.4 留给封面片头，拼接占 0.4~1.0；无片头时：拼接占 0.1~1.0
    prog_start, prog_span = (0.4, 0.6) if intro_path else (0.1, 0.9)

    def on_prog(p: float, msg: str = "") -> None:
        # on_prog 是同步回调（在 ffmpeg 子线程里跑），用 run_coroutine_threadsafe
        # 把协程安全地调度回主事件循环，避免「coroutine was never awaited」。
        asyncio.run_coroutine_threadsafe(
            task_manager.update_progress(job_id, prog_start + p * prog_span, msg or "拼接中"),
            main_loop,
        )

    res = await concat_clips(
        selected, out_path,
        transition=rule.transition,
        transition_dur=rule.transition_duration,
        intro_path=intro_path,
        on_progress=on_prog,
    )
    if not res.success:
        raise RuntimeError(f"拼接失败: {res.error}")

    await task_manager.update_progress(job_id, 1.0, "完成")
    return {
        "output_path": res.output_path,
        "duration": res.duration,
        "clip_count": res.clip_count,
    }


async def _build_intro_stage(
    job_id: str,
    project_id: str,
    proj: MixProject,
    rule: MixRule,
    selected: list,
) -> str | None:
    """生成封面片头：先生成三版封面（写回 MixProject），再合成 intro.mp4。

    返回 intro.mp4 路径；任一环节失败则返回 None（拼接照常进行，只是没有片头）。
    进度阶段映射：选片已完成(0.1)，封面 0.1~0.3，intro 0.3~0.4。
    """
    import sqlalchemy as sa
    from app.services.mix.concat import _probe_dims

    # 4a. 自动生成封面（generate_covers 需要 clip.song.title）
    await task_manager.update_progress(job_id, 0.12, "生成封面片头素材")
    for sel in selected:
        # select_clips 是 join 查询，clip.song 关系未加载，这里显式挂上
        sel.clip.song = sel.song
    cover_clips = [sel.clip for sel in selected]

    main_loop = asyncio.get_running_loop()

    def cover_prog(p: float, msg: str = "") -> None:
        asyncio.run_coroutine_threadsafe(
            task_manager.update_progress(job_id, 0.1 + p * 0.2, msg or "生成封面中"),
            main_loop,
        )

    cover_res = await generate_covers(proj, cover_clips, on_progress=cover_prog)
    if not cover_res.success:
        logger.warning("[render_mix %s] 封面生成失败，跳过片头: %s", job_id, cover_res.error)
        return None

    # 写回封面路径
    async with db_session() as s:
        await s.execute(
            sa.update(MixProject).where(MixProject.id == project_id).values(
                cover_landscape_path=cover_res.landscape_path,
                cover_portrait_path=cover_res.portrait_path,
                cover_ratio_4_3_path=cover_res.ratio_4_3_path,
            )
        )
        await s.commit()

    # 4b. 按项目 ratio 选片头封面
    ratio = rule.ratio or proj.ratio or "16:9"
    if ratio == "9:16":
        cover_path = cover_res.portrait_path
    else:
        cover_path = cover_res.landscape_path  # 16:9 及其它用横屏
    if not cover_path or not Path(cover_path).exists():
        logger.warning("[render_mix %s] 片头封面文件不存在，跳过片头", job_id)
        return None

    # 4c. 合成 intro.mp4（分辨率取第一个正片片段）
    w, h = await _probe_dims(selected[0].clip.path)
    work = media_subdir("outputs") / "_work"
    work.mkdir(parents=True, exist_ok=True)
    intro_out = work / f"intro_{uuid.uuid4().hex[:6]}.mp4"

    await task_manager.update_progress(job_id, 0.32, "合成封面片头")
    intro_path = await build_intro(
        cover_path=cover_path,
        out_path=intro_out,
        w=w, h=h,
        duration=rule.intro_duration,
        fade_out_dur=rule.intro_fade_out,
        label=f"render_mix_{job_id[:8]}",
    )
    if not intro_path:
        logger.warning("[render_mix %s] 片头合成失败，跳过片头", job_id)
        return None

    await task_manager.update_progress(job_id, 0.4, "封面片头就绪")
    return intro_path


async def llm_auto_mix_task(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """AI 自动混排：LLM 选歌编排 → 建项目 → 生成标题/简介/标签 → 可选自动合成。

    payload:
      - count: 要选的歌曲数量
      - prompt: 需求描述（选填）
      - ratio / transition / transition_duration: 项目参数
      - auto_render: 选好后是否自动提交合成任务
    """
    count = int(payload["count"])
    prompt = (payload.get("prompt") or "").strip() or None
    ratio = payload.get("ratio") or "16:9"
    transition = payload.get("transition") or "xfade"
    transition_duration = float(payload.get("transition_duration", 0.5))
    auto_render = bool(payload.get("auto_render", True))

    logger.info("[llm_auto_mix %s] count=%s ratio=%s prompt=%s",
                job_id, count, ratio, (prompt or "")[:50])

    # 1. AI 选歌（LLM 不可用/输出异常时内部已兜底，不会抛错）
    await task_manager.update_progress(job_id, 0.05, "读取本地曲库")
    async with db_session() as s:
        selection = await auto_select(s, count=count, prompt=prompt, ratio=ratio)
    if not selection.clip_ids:
        raise ValueError(selection.warning or "没有可选的已就绪片段")
    logger.info("[llm_auto_mix %s] AI 选中 %d 首", job_id, len(selection.clip_ids))

    # 2. 取选中歌曲的元数据（用于项目名兜底 + 文案生成）
    async with db_session() as s:
        rows = await s.execute(
            sa.select(Clip, Song)
            .join(Song, Clip.song_id == Song.id)
            .where(Clip.id.in_(selection.clip_ids))
        )
        by_clip = {c.id: song for c, song in rows.all()}
    songs = [
        {"title": by_clip[cid].title, "artist": by_clip[cid].artist, "style": by_clip[cid].style}
        for cid in selection.clip_ids if cid in by_clip
    ]

    name = selection.mix_title or fallback_title(songs)

    # 3. 创建项目：AI 编排顺序直接作为 custom_order（候选已按宽高比预筛过）
    await task_manager.update_progress(job_id, 0.35, f"已选 {len(selection.clip_ids)} 首，创建项目")
    rule = {
        "filter": {"ratio": ratio},
        "sort": "custom",
        "custom_order": selection.clip_ids,
        "ratio": ratio,
        "transition": transition,
        "transition_duration": transition_duration,
        "intro_cover": True,
        "intro_duration": 2.0,
    }
    async with db_session() as s:
        proj = MixProject(
            name=name, ratio=ratio,
            rule_json=json.dumps(rule, ensure_ascii=False),
            status="draft",
        )
        s.add(proj)
        await s.commit()
        await s.refresh(proj)
        project_id = proj.id

    # 4. 生成发布文案（内部有兜底，不抛错）
    await task_manager.update_progress(job_id, 0.5, "AI 生成标题 / 简介 / 标签")
    info = await generate_publish_info(name, songs)
    async with db_session() as s:
        await s.execute(
            sa.update(MixProject).where(MixProject.id == project_id).values(
                publish_title=info.title or None,
                publish_description=info.description or None,
                publish_tags_json=json.dumps(info.tags, ensure_ascii=False) if info.tags else None,
            )
        )
        await s.commit()

    # 5. 可选自动合成（封面会在合成时随封面片头一起生成）
    render_job_id = None
    if auto_render:
        await task_manager.update_progress(job_id, 0.85, "提交合成任务")
        render_job_id = await task_manager.submit(JOB_RENDER_MIX, {"project_id": project_id})

    await task_manager.update_progress(job_id, 0.95, "完成")
    result: dict[str, Any] = {
        "project_id": project_id,
        "name": name,
        "count": len(selection.clip_ids),
        "render_job_id": render_job_id,
    }
    if selection.note:
        result["note"] = selection.note
    warnings = [w for w in (selection.warning, info.error) if w]
    if warnings:
        result["warning"] = "；".join(warnings)
    return result


def register() -> None:
    task_manager.register(JOB_RENDER_MIX, render_mix)
    task_manager.register(JOB_LLM_AUTO_MIX, llm_auto_mix_task)
