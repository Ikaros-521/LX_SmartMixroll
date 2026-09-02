"""流水线编排任务：一键搜索→下载→合成→混排。

把三个阶段串成一个任务，整体进度按阶段分配：
  0.00~0.35  爬取下载
  0.35~0.90  批量合成
  0.90~1.00  混排拼接
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Any

import sqlalchemy as sa

from app.core.logging import get_logger
from app.db.session import db_session
from app.models import MixProject, Pipeline, Song
from app.models.job import JOB_PIPELINE, JOB_RENDER_MIX
from app.tasks.task_manager import task_manager

logger = get_logger(__name__)


async def run_pipeline(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """执行流水线。

    payload:
      - pipeline_id: Pipeline.id
    """
    pipeline_id = payload["pipeline_id"]
    logger.info("[pipeline %s] 开始, pipeline=%s", job_id, pipeline_id)

    # 读配置
    async with db_session() as s:
        pl = await s.get(Pipeline, pipeline_id)
        if not pl:
            raise ValueError(f"流水线不存在: {pipeline_id}")
        config = json.loads(pl.config_json) if pl.config_json else {}
        pl_name = pl.name

    source = config.get("source", "netease")
    keyword = config.get("keyword", "")
    crawl_limit = int(config.get("crawl_limit", 5))
    ratio = config.get("ratio", "16:9")
    mode = config.get("mode", "full")
    skip_existing_render = config.get("skip_existing_render", True)
    mix_cfg = config.get("mix") or {}

    stages: list[dict] = []
    song_ids: list[str] = []
    clip_ids: list[str] = []
    project_id: str | None = None
    output_path: str | None = None

    # ============ 阶段 1：爬取下载 ============
    await task_manager.update_progress(job_id, 0.02, f"阶段1/3 搜索下载: {keyword}")
    crawl_result = await _stage_crawl(job_id, source, keyword, crawl_limit)
    stages.append({"stage": "crawl", **crawl_result})
    song_ids = crawl_result.get("song_ids", [])
    downloaded = crawl_result.get("downloaded", 0)

    if not song_ids or downloaded == 0:
        raise RuntimeError(
            f"爬取阶段无可用歌曲（found={crawl_result.get('found')} "
            f"downloaded={downloaded}）。可能是网络问题或版权限制。"
        )

    # ============ 阶段 2：批量合成 ============
    await task_manager.update_progress(
        job_id, 0.36, f"阶段2/3 批量合成 {downloaded} 首 ({ratio}/{mode})"
    )
    render_result = await _stage_render(
        job_id, song_ids, ratio, mode, skip_existing_render
    )
    stages.append({"stage": "render", **render_result})
    clip_ids = render_result.get("clip_ids", [])

    if not clip_ids:
        raise RuntimeError("合成阶段无产出片段")

    # ============ 阶段 3：混排 ============
    mix_name = mix_cfg.get("name") or f"{pl_name} 合集"
    await task_manager.update_progress(
        job_id, 0.91, f"阶段3/3 混排拼接 ({len(clip_ids)} 个片段)"
    )
    mix_result = await _stage_mix(job_id, mix_name, ratio, mix_cfg, clip_ids)
    stages.append({"stage": "mix", **mix_result})
    project_id = mix_result.get("project_id")
    output_path = mix_result.get("output_path")

    await task_manager.update_progress(job_id, 1.0, "流水线完成")

    # 更新 Pipeline 最近执行信息
    async with db_session() as s:
        await s.execute(
            sa.update(Pipeline).where(Pipeline.id == pipeline_id).values(
                last_run_id=job_id,
                last_run_at=dt.datetime.utcnow().isoformat(),
            )
        )
        await s.commit()

    logger.info("[pipeline %s] 完成: songs=%d clips=%d project=%s",
                job_id, len(song_ids), len(clip_ids), project_id)
    return {
        "stages": stages,
        "song_ids": song_ids,
        "clip_ids": clip_ids,
        "mix_project_id": project_id,
        "output_path": output_path,
    }


async def _stage_crawl(
    job_id: str, source: str, keyword: str, limit: int
) -> dict:
    """阶段1：搜索+下载。直接调 provider 逻辑（复用 crawl_songs 的核心）。"""
    from app.services.providers import get_provider
    from app.core.config import media_subdir

    provider = get_provider(source)
    if provider is None:
        return {"found": 0, "downloaded": 0, "song_ids": [], "error": f"未知源: {source}"}

    await task_manager.update_progress(job_id, 0.05, f"搜索 '{keyword}'")
    metas = await provider.search(keyword, limit=limit)
    if not metas:
        return {"found": 0, "downloaded": 0, "song_ids": [], "error": "无搜索结果"}

    audio_dir = media_subdir("audio")
    song_ids: list[str] = []
    downloaded = 0
    failed = 0

    for i, meta in enumerate(metas):
        pct = 0.05 + (i / max(1, len(metas))) * 0.30
        await task_manager.update_progress(
            job_id, pct, f"下载 [{i+1}/{len(metas)}] {meta.title}"
        )
        async with db_session() as s:
            existing = await s.execute(
                sa.select(Song).where(
                    Song.source == meta.source, Song.source_id == meta.source_id
                ).limit(1)
            )
            song = existing.scalar_one_or_none()
            if song and song.status == "ready" and song.audio_path:
                song_ids.append(song.id)
                continue
            if not song:
                song = Song(
                    source=meta.source, source_id=meta.source_id,
                    title=meta.title, artist=meta.artist, album=meta.album,
                    duration=meta.duration, cover_url=meta.cover_url, heat=meta.heat,
                    status="pending",
                )
                s.add(song)
                await s.commit()
                await s.refresh(song)
            sid = song.id

        try:
            result = await provider.download(meta, str(audio_dir))
            async with db_session() as s:
                song = await s.get(Song, sid)
                if result.success and result.audio_path:
                    song.audio_path = result.audio_path
                    song.lrc_path = result.lrc_path
                    song.lrc_format = result.lrc_format
                    song.duration = result.actual_duration or result.meta.duration or song.duration
                    song.album = result.meta.album or song.album
                    song.status = "ready"
                    song_ids.append(sid)
                    downloaded += 1
                else:
                    song.status = "error"
                    song.error = (result.error or "下载失败")[:500]
                    failed += 1
                await s.commit()
        except Exception as e:
            failed += 1
            logger.warning("[pipeline] 下载失败 %s: %s", meta.title, e)

    return {
        "found": len(metas), "downloaded": downloaded, "failed": failed,
        "song_ids": song_ids,
    }


async def _stage_render(
    job_id: str, song_ids: list[str], ratio: str, mode: str, skip_existing: bool
) -> dict:
    """阶段2：批量合成。为每首歌保证 (song,ratio,mode) 唯一后提交并等待合成任务。"""
    import random as _random
    from sqlalchemy import func as _func
    from app.api.deps import get_default_template
    from app.models import Clip, Wallpaper
    from app.models.job import JOB_RENDER_CLIP
    from app.services.clip_lifecycle import (
        ACTION_REUSE_READY, prepare_clip_slot,
    )

    async with db_session() as s:
        t = await get_default_template(s)
        template_id = t.id if t else None
    if not template_id:
        raise RuntimeError("无默认模板")

    async def _random_wp_id(session) -> str | None:
        """从素材库随机挑一个可用壁纸 id。"""
        q = sa.select(Wallpaper.id).where(
            Wallpaper.status == "ready", Wallpaper.local_path.isnot(None),
        )
        total = (await session.execute(
            sa.select(_func.count()).select_from(q.subquery())
        )).scalar() or 0
        if total <= 0:
            return None
        off = _random.randint(0, total - 1)
        return (await session.execute(q.offset(off).limit(1))).scalar_one_or_none()

    # 为每首歌准备唯一槽位（每个 Clip 随机分配一个壁纸）
    # 元素: (song_id, clip_id, wp_id, action)
    clip_specs: list[tuple[str, str, str | None, str]] = []
    async with db_session() as s:
        for sid in song_ids:
            wp_id = await _random_wp_id(s)
            clip, action = await prepare_clip_slot(
                s,
                song_id=sid, ratio=ratio, mode=mode,
                template_id=template_id, wallpaper_id=wp_id,
                reuse_ready=skip_existing,
            )
            await s.commit()
            await s.refresh(clip)
            clip_specs.append((sid, clip.id, wp_id, action))

    # 逐个提交并等待（受全局并发信号量限制）
    # REUSE_READY / REUSE_BUSY 表示已有/在跑，无需再提交合成任务
    rendered_clip_ids: list[str] = []
    total = len(clip_specs)
    for i, (sid, cid, wp_id, action) in enumerate(clip_specs):
        pct = 0.36 + (i / max(1, total)) * 0.54
        # 取歌名用于进度显示
        async with db_session() as s:
            song = await s.get(Song, sid)
            title = song.title if song else sid[:8]

        if action == ACTION_REUSE_READY:
            rendered_clip_ids.append(cid)
            logger.info("[pipeline] 复用现成片段 %s (%s)", title, cid)
            continue
        if action == "reused_busy":
            # 等待已在跑的合成任务完成
            await task_manager.update_progress(job_id, pct, f"等待合成 [{i+1}/{total}] {title}")
            from app.services.clip_lifecycle import wait_clip_ready
            ok, err = await wait_clip_ready(cid, timeout=300)
            if ok:
                rendered_clip_ids.append(cid)
            else:
                logger.warning("[pipeline] 等待合成失败 %s: %s", title, err)
            continue

        await task_manager.update_progress(
            job_id, pct, f"合成 [{i+1}/{total}] {title}"
        )
        try:
            render_job_id = await task_manager.submit(
                JOB_RENDER_CLIP,
                {"song_id": sid, "wallpaper_id": wp_id, "template_id": template_id,
                 "clip_id": cid, "ratio": ratio, "mode": mode},
            )
            await _wait_subjob(render_job_id, timeout=300)
            rendered_clip_ids.append(cid)
        except Exception as e:
            logger.warning("[pipeline] 合成失败 %s: %s", title, e)

    return {"total": total, "rendered": len(rendered_clip_ids), "clip_ids": rendered_clip_ids}


async def _stage_mix(
    job_id: str, name: str, ratio: str, mix_cfg: dict, clip_ids: list[str]
) -> dict:
    """阶段3：创建混排项目（自定义顺序=合成顺序）+ 拼接。"""
    from app.services.mix.mixer import MixRule, T_NONE, T_XFADE

    transition = mix_cfg.get("transition", "xfade")
    transition_dur = float(mix_cfg.get("transition_duration", 0.5))
    rule = MixRule(
        filter={"ratio": ratio, "clip_ids": clip_ids},
        sort="custom",
        custom_order=clip_ids,
        ratio=ratio,
        transition=transition if transition in ("none", "fade", "xfade") else T_XFADE,
        transition_duration=transition_dur,
        max_count=mix_cfg.get("max_count"),
        max_total_duration=mix_cfg.get("max_total_duration"),
    )

    async with db_session() as s:
        proj = MixProject(
            name=name, ratio=ratio,
            rule_json=json.dumps({
                "filter": rule.filter, "sort": rule.sort,
                "custom_order": rule.custom_order, "ratio": rule.ratio,
                "transition": rule.transition,
                "transition_duration": rule.transition_duration,
                "max_count": rule.max_count, "max_total_duration": rule.max_total_duration,
            }, ensure_ascii=False),
            status="rendering",
        )
        s.add(proj)
        await s.commit()
        await s.refresh(proj)
        project_id = proj.id

    # 调用 render_mix 任务并等待
    mix_job_id = await task_manager.submit(JOB_RENDER_MIX, {"project_id": project_id})
    result = await _wait_subjob(mix_job_id, timeout=600)

    # 取产物
    async with db_session() as s:
        proj = await s.get(MixProject, project_id)
        output_path = proj.output_path if proj else None
        total_duration = proj.total_duration if proj else None

    return {
        "project_id": project_id,
        "output_path": output_path,
        "total_duration": total_duration,
        "job_id": mix_job_id,
    }


async def _wait_subjob(job_id: str, timeout: int = 300) -> dict:
    """等待子任务完成。"""
    from app.models import Job

    import asyncio
    for _ in range(timeout * 2):
        async with db_session() as s:
            job = await s.get(Job, job_id)
            if job and job.status in ("success", "failed", "interrupted", "canceled"):
                if job.status != "success":
                    raise RuntimeError(
                        f"子任务 {job_id} 未成功: {job.status} {job.error or ''}"
                    )
                return {"status": job.status}
        await asyncio.sleep(0.5)
    raise TimeoutError(f"子任务 {job_id} 超时")


def register() -> None:
    task_manager.register(JOB_PIPELINE, run_pipeline)
