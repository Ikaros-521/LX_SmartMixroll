"""Tool Registry：将现有服务能力封装为 LLM 可调用的标准化工具。

每个 Tool 有：
- name: 工具名（LLM 调用时使用）
- description: 功能描述（喂给 LLM）
- parameters: JSON Schema（参数定义）
- handler: 异步执行函数

这样 Agent 可以通过 function calling 来调度现有的所有能力。
"""
from __future__ import annotations

import json
import random
from typing import Any, Callable, Coroutine

import sqlalchemy as sa

from app.core.config import media_subdir
from app.core.logging import get_logger
from app.db.session import db_session
from app.models import Clip, MixProject, Song, Wallpaper
from app.models.job import JOB_RENDER_CLIP, JOB_RENDER_MIX

logger = get_logger(__name__)

# ──────────────────────────────────────────────
# Tool 定义
# ──────────────────────────────────────────────

ToolHandler = Callable[..., Coroutine[Any, Any, dict[str, Any]]]


class ToolDef:
    """一个已注册的工具。"""
    __slots__ = ("name", "description", "parameters", "handler")

    def __init__(
        self,
        name: str,
        description: str,
        parameters: dict[str, Any],
        handler: ToolHandler,
    ) -> None:
        self.name = name
        self.description = description
        self.parameters = parameters
        self.handler = handler

    def to_openai(self) -> dict[str, Any]:
        """转为 OpenAI function-calling 格式。"""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    """工具注册表。"""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDef] = {}

    def register(self, tool: ToolDef) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> ToolDef | None:
        return self._tools.get(name)

    def list_openai(self) -> list[dict[str, Any]]:
        return [t.to_openai() for t in self._tools.values()]

    async def call(self, name: str, arguments: dict[str, Any]) -> str:
        """调用工具并返回 JSON 字符串结果。"""
        tool = self._tools.get(name)
        if not tool:
            return json.dumps({"error": f"未知工具: {name}"}, ensure_ascii=False)
        try:
            logger.info("Agent 调用工具: %s(%s)", name,
                        json.dumps(arguments, ensure_ascii=False)[:200])
            result = await tool.handler(**arguments)
            return json.dumps(result, ensure_ascii=False)
        except Exception as e:
            logger.warning("工具调用失败 %s: %s", name, e)
            return json.dumps({"error": str(e)}, ensure_ascii=False)


# ──────────────────────────────────────────────
# 工具 handler 实现
# ──────────────────────────────────────────────

async def _search_songs(keyword: str, source: str = "netease", limit: int = 10) -> dict[str, Any]:
    """搜索歌曲（不下载）。"""
    from app.services.providers import get_provider
    provider = get_provider(source)
    if not provider:
        return {"error": f"未知音乐源: {source}", "songs": []}
    metas = await provider.search(keyword, limit=limit)
    songs = [
        {
            "source": m.source, "source_id": m.source_id,
            "title": m.title, "artist": m.artist or "",
            "album": m.album or "", "duration": m.duration,
            "heat": m.heat,
        }
        for m in metas
    ]
    return {"songs": songs, "total": len(songs), "keyword": keyword}


async def _download_song(source_id: str, source: str = "netease", title: str = "", artist: str = "") -> dict[str, Any]:
    """下载单首歌曲（音频 + 歌词）。"""
    from app.services.providers import SongMeta, get_provider

    provider = get_provider(source)
    if not provider:
        return {"error": f"未知音乐源: {source}", "success": False}

    # 先查是否已存在且 ready
    async with db_session() as s:
        existing = await s.execute(
            sa.select(Song).where(
                Song.source == source, Song.source_id == source_id
            ).limit(1)
        )
        song = existing.scalar_one_or_none()
        if song and song.status == "ready" and song.audio_path:
            return {
                "success": True, "song_id": song.id, "title": song.title,
                "artist": song.artist or "", "duration": song.duration,
                "cached": True,
            }

    meta = SongMeta(
        source=source, source_id=source_id,
        title=title, artist=artist,
    )
    audio_dir = media_subdir("audio")

    # 确保 Song 行存在
    if not song:
        async with db_session() as s:
            song = Song(
                source=source, source_id=source_id,
                title=title, artist=artist,
                status="pending",
            )
            s.add(song)
            await s.commit()
            await s.refresh(song)

    try:
        result = await provider.download(meta, str(audio_dir))
        async with db_session() as s:
            song = await s.get(Song, song.id)
            if result.success and result.audio_path:
                song.audio_path = result.audio_path
                song.lrc_path = result.lrc_path
                song.lrc_format = result.lrc_format
                song.duration = result.meta.duration or song.duration
                song.album = result.meta.album or song.album
                song.status = "ready"
            else:
                song.status = "error"
                song.error = (result.error or "下载失败")[:500]
            await s.commit()
        return {
            "success": result.success,
            "song_id": song.id,
            "title": title,
            "audio_path": result.audio_path if result.success else None,
            "error": result.error if not result.success else None,
        }
    except Exception as e:
        return {"success": False, "song_id": song.id, "error": str(e)}


async def _check_song_cache(source_ids: list[str] | None = None, keyword: str = "", source: str = "netease") -> dict[str, Any]:
    """查询本地已缓存/已下载的歌曲。"""
    async with db_session() as s:
        q = sa.select(Song).where(Song.status == "ready")
        if source_ids:
            q = q.where(Song.source_id.in_(source_ids))
        if source:
            q = q.where(Song.source == source)
        if keyword:
            q = q.where(
                sa.or_(
                    Song.title.contains(keyword),
                    Song.artist.contains(keyword),
                )
            )
        rows = (await s.execute(q.limit(100))).scalars().all()
        songs = [
            {
                "song_id": r.id, "source_id": r.source_id,
                "title": r.title, "artist": r.artist or "",
                "duration": r.duration, "status": r.status,
                "has_audio": bool(r.audio_path),
                "has_lyrics": bool(r.lrc_path),
            }
            for r in rows
        ]
        return {"songs": songs, "total": len(songs)}


async def _check_clip_cache(song_ids: list[str] | None = None, ratio: str = "16:9", mode: str = "full") -> dict[str, Any]:
    """查询已有合成片段。

    每首歌曲对 (ratio, mode) 唯一（系统保证），查到的即为最终产物。
    """
    async with db_session() as s:
        q = sa.select(Clip).where(Clip.status == "ready")
        if song_ids:
            q = q.where(Clip.song_id.in_(song_ids))
        if ratio:
            q = q.where(Clip.ratio == ratio)
        if mode:
            q = q.where(Clip.mode == mode)
        rows = (await s.execute(q.limit(200))).scalars().all()
        clips = [
            {
                "clip_id": r.id, "song_id": r.song_id,
                "ratio": r.ratio, "mode": r.mode,
                "duration": r.duration, "path": r.path,
                "width": r.width, "height": r.height,
            }
            for r in rows
        ]
        return {"clips": clips, "total": len(clips)}


async def _render_clip(
    song_id: str, ratio: str = "16:9", mode: str = "full",
    wallpaper_id: str | None = None, template_id: str | None = None,
) -> dict[str, Any]:
    """提交单首歌曲合成任务并等待完成。

    幂等：保证 (song_id, ratio, mode) 唯一。已有 ready 片段则复用；
    error 片段则删除重建；无则新建。不主动覆盖 ready（由用户/上层显式删除重做）。
    """
    from app.api.deps import get_default_template
    from app.tasks.task_manager import task_manager
    from app.services.clip_lifecycle import (
        ACTION_REUSE_BUSY, ACTION_REUSE_READY, prepare_clip_slot, wait_clip_ready,
    )

    async with db_session() as s:
        song = await s.get(Song, song_id)
        if not song:
            return {"error": f"歌曲不存在: {song_id}", "success": False}
        if song.status != "ready" or not song.audio_path:
            return {"error": f"歌曲未就绪: {song.title}", "success": False}

        if not template_id:
            t = await get_default_template(s)
            template_id = t.id if t else None
        if not template_id:
            return {"error": "无可用模板", "success": False}

        if not wallpaper_id:
            q = sa.select(Wallpaper.id).where(
                Wallpaper.status == "ready", Wallpaper.local_path.isnot(None),
            )
            total = (await s.execute(
                sa.select(sa.func.count()).select_from(q.subquery())
            )).scalar() or 0
            if total > 0:
                off = random.randint(0, total - 1)
                wallpaper_id = (
                    await s.execute(q.offset(off).limit(1))
                ).scalar_one_or_none()

        # 保证 (song, ratio, mode) 唯一：幂等策略（有 ready 就复用）
        clip, action = await prepare_clip_slot(
            s,
            song_id=song_id, ratio=ratio, mode=mode,
            template_id=template_id, wallpaper_id=wallpaper_id,
            reuse_ready=True,
        )
        await s.commit()
        clip_id = clip.id

    if action == ACTION_REUSE_READY:
        return {
            "success": True, "clip_id": clip_id,
            "cached": True, "message": "已有现成片段，跳过合成",
        }
    if action == ACTION_REUSE_BUSY:
        # 该规格已有进行中任务，等待其完成
        ok, err = await wait_clip_ready(clip_id, timeout=300)
        if ok:
            return {"success": True, "clip_id": clip_id, "message": "等待已有合成任务完成"}
        return {"success": False, "clip_id": clip_id, "error": err or "等待合成超时"}

    # 提交并等待（created_new / replaced）
    job_id = await task_manager.submit(
        JOB_RENDER_CLIP,
        {"song_id": song_id, "wallpaper_id": wallpaper_id,
         "template_id": template_id, "clip_id": clip_id,
         "ratio": ratio, "mode": mode},
    )
    # 等待子任务完成（最多300秒）
    import asyncio
    from app.models import Job
    for _ in range(300 * 2):
        async with db_session() as s:
            job = await s.get(Job, job_id)
            if job and job.status in ("success", "failed", "canceled"):
                if job.status != "success":
                    return {"success": False, "clip_id": clip_id, "error": job.error or "合成失败"}
                return {"success": True, "clip_id": clip_id}
        await asyncio.sleep(0.5)
    return {"success": False, "clip_id": clip_id, "error": "合成超时"}


async def _create_mix_project(
    clip_ids: list[str],
    name: str = "AI 混排合集",
    ratio: str = "16:9",
    transition: str = "xfade",
    transition_duration: float = 0.5,
) -> dict[str, Any]:
    """创建混排项目并拼接长视频。"""
    from app.services.mix.mixer import MixRule, T_XFADE
    from app.tasks.task_manager import task_manager

    transition = transition if transition in ("none", "fade", "xfade") else T_XFADE

    rule = MixRule(
        filter={"ratio": ratio, "clip_ids": clip_ids},
        sort="custom",
        custom_order=clip_ids,
        ratio=ratio,
        transition=transition,
        transition_duration=transition_duration,
    )

    async with db_session() as s:
        proj = MixProject(
            name=name, ratio=ratio,
            rule_json=json.dumps({
                "filter": rule.filter, "sort": rule.sort,
                "custom_order": rule.custom_order, "ratio": rule.ratio,
                "transition": rule.transition,
                "transition_duration": rule.transition_duration,
                "max_count": None, "max_total_duration": None,
            }, ensure_ascii=False),
            status="rendering",
        )
        s.add(proj)
        await s.commit()
        await s.refresh(proj)
        project_id = proj.id

    # 提交并等待拼接任务
    job_id = await task_manager.submit(JOB_RENDER_MIX, {"project_id": project_id})

    import asyncio
    from app.models import Job
    for _ in range(600 * 2):
        async with db_session() as s:
            job = await s.get(Job, job_id)
            if job and job.status in ("success", "failed", "canceled"):
                if job.status != "success":
                    return {"success": False, "project_id": project_id, "error": job.error or "拼接失败"}
                break
        await asyncio.sleep(0.5)

    # 取产物
    async with db_session() as s:
        proj = await s.get(MixProject, project_id)
        return {
            "success": True,
            "project_id": project_id,
            "output_path": proj.output_path if proj else None,
            "total_duration": proj.total_duration if proj else None,
        }


async def _generate_publish_info(project_id: str) -> dict[str, Any]:
    """为混排项目一键生成发布信息（标题/简介/标签）并写回。

    复用 JOB_GENERATE_PUBLISH_INFO 任务：加载项目片段 → 调专用文案 LLM → 落库
    到 MixProject。幂等：重复调用会用新结果覆盖旧发布信息。
    """
    import asyncio

    from app.models.job import JOB_GENERATE_PUBLISH_INFO, Job
    from app.tasks.task_manager import task_manager

    job_id = await task_manager.submit(
        JOB_GENERATE_PUBLISH_INFO, {"project_id": project_id},
    )
    # 文案 LLM 调用通常 10~30 秒，给 180 秒兜底
    for _ in range(180 * 2):
        async with db_session() as s:
            job = await s.get(Job, job_id)
            if job and job.status in ("success", "failed", "canceled"):
                if job.status != "success":
                    return {
                        "success": False, "project_id": project_id,
                        "error": (job.error or "生成发布信息失败")[:500],
                    }
                try:
                    result = json.loads(job.result_json) if job.result_json else {}
                except json.JSONDecodeError:
                    result = {}
                out: dict[str, Any] = {
                    "success": True,
                    "project_id": project_id,
                    "title": result.get("title"),
                    "description": result.get("description"),
                    "tags": result.get("tags") or [],
                }
                # 文案 LLM 不可用走兜底时带 warning，让 Agent 知道这是降级文案
                if result.get("warning"):
                    out["warning"] = result["warning"]
                return out
        await asyncio.sleep(0.5)
    return {"success": False, "project_id": project_id, "error": "生成发布信息超时"}


async def _generate_cover(project_id: str) -> dict[str, Any]:
    """为混排项目一键生成封面图（横屏/竖屏/4:3 三版）并写回。

    复用 JOB_GENERATE_COVER 任务：截取每个片段画面 → Pillow 拼图 → 落库。
    要求项目已通过 create_mix_project 产出片段（MixItem）。
    """
    import asyncio

    from app.models.job import JOB_GENERATE_COVER, Job
    from app.tasks.task_manager import task_manager

    job_id = await task_manager.submit(
        JOB_GENERATE_COVER, {"project_id": project_id},
    )
    # 封面涉及 ffmpeg 截图 + Pillow 拼图，给 300 秒
    for _ in range(300 * 2):
        async with db_session() as s:
            job = await s.get(Job, job_id)
            if job and job.status in ("success", "failed", "canceled"):
                if job.status != "success":
                    return {
                        "success": False, "project_id": project_id,
                        "error": (job.error or "生成封面失败")[:500],
                    }
                try:
                    result = json.loads(job.result_json) if job.result_json else {}
                except json.JSONDecodeError:
                    result = {}
                return {
                    "success": True,
                    "project_id": project_id,
                    "cover_landscape_path": result.get("cover_landscape_path"),
                    "cover_portrait_path": result.get("cover_portrait_path"),
                    "cover_ratio_4_3_path": result.get("cover_ratio_4_3_path"),
                }
        await asyncio.sleep(0.5)
    return {"success": False, "project_id": project_id, "error": "生成封面超时"}


async def _publish_video(
    project_id: str,
    platform: str = "bilibili",
    account: str = "main",
    headless: bool = True,
) -> dict[str, Any]:
    """一键发布混排视频到视频平台（当前支持 bilibili）。

    前置：项目已通过 create_mix_project 合成视频；建议已通过 generate_publish_info
    和 generate_cover 生成发布素材（否则会用项目名兜底）。
    发布账号必须已在 /api/v1/publish/accounts/{platform}/login 登录过。

    通过浏览器自动化上传视频：填标题/描述/标签 → 上传封面 → 点投稿 → 等待成功。
    会拉起独立子进程执行（崩溃隔离），进度经 task 转发。
    """
    import asyncio

    from app.models.job import JOB_PUBLISH, Job
    from app.services.publish.browser._cookie import has_account
    from app.services.publish.browser.types import is_implemented_platform
    from app.tasks.task_manager import task_manager

    # 前置校验：平台已实现 + 账号已登录
    if not is_implemented_platform(platform):
        return {
            "success": False, "project_id": project_id,
            "error": f"平台 {platform} 暂未实现发布功能（当前仅支持 bilibili）",
        }
    if not has_account(platform, account):
        return {
            "success": False, "project_id": project_id,
            "error": f"{platform} 账号 {account} 未登录，请先在前端发布页面扫码登录",
        }

    job_id = await task_manager.submit(
        JOB_PUBLISH,
        {
            "project_id": project_id,
            "platform": platform,
            "account": account,
            "headless": headless,
        },
    )
    # 发布涉及视频上传 + 转码等待，耗时较长，给 900 秒兜底
    for _ in range(900 * 2):
        async with db_session() as s:
            job = await s.get(Job, job_id)
            if job and job.status in ("success", "failed", "canceled"):
                if job.status != "success":
                    return {
                        "success": False, "project_id": project_id,
                        "job_id": job_id,
                        "error": (job.error or "发布失败")[:500],
                    }
                try:
                    result = json.loads(job.result_json) if job.result_json else {}
                except json.JSONDecodeError:
                    result = {}
                return {
                    "success": bool(result.get("success")),
                    "project_id": project_id,
                    "job_id": job_id,
                    "publish_task_id": result.get("publish_task_id"),
                    "platform": platform,
                    "account": account,
                    "status": result.get("status"),
                    "message": result.get("message", ""),
                    "url": result.get("url"),
                }
        await asyncio.sleep(0.5)
    return {"success": False, "project_id": project_id, "job_id": job_id, "error": "发布超时"}


async def _list_wallpapers(theme: str = "", limit: int = 20) -> dict[str, Any]:
    """列出可用壁纸。"""
    async with db_session() as s:
        q = sa.select(Wallpaper).where(
            Wallpaper.status == "ready", Wallpaper.local_path.isnot(None),
        )
        if theme:
            q = q.where(Wallpaper.theme == theme)
        rows = (await s.execute(q.limit(limit))).scalars().all()
        items = [
            {"id": r.id, "theme": r.theme or "", "source": r.source,
             "duration": r.duration, "width": r.width, "height": r.height}
            for r in rows
        ]
        return {"wallpapers": items, "total": len(items)}

async def _get_hot_songs(source: str = "netease", limit: int = 20) -> dict[str, Any]:
    """获取热歌/排行榜歌曲。会按热度排序搜索结果。"""
    from app.services.providers import get_provider

    provider = get_provider(source)
    if not provider:
        return {"error": f"未知音乐源: {source}", "songs": []}

    # 用热门关键词搜索
    hot_keywords = ["热门", "热歌", "排行榜", "新歌", "流行", "推荐"]
    all_metas: list[Any] = []
    seen_ids: set[str] = set()

    for kw in hot_keywords:
        if len(all_metas) >= limit:
            break
        try:
            metas = await provider.search(kw, limit=limit)
            for m in metas:
                if m.source_id not in seen_ids:
                    seen_ids.add(m.source_id)
                    all_metas.append(m)
        except Exception as e:
            logger.warning("热歌搜索 '%s' 失败: %s", kw, e)

    # 按热度降序
    all_metas.sort(key=lambda m: m.heat, reverse=True)
    all_metas = all_metas[:limit]

    songs = [
        {
            "source": m.source, "source_id": m.source_id,
            "title": m.title, "artist": m.artist or "",
            "heat": m.heat, "duration": m.duration,
        }
        for m in all_metas
    ]
    return {"songs": songs, "total": len(songs)}


async def _list_songs(
    source: str = "", status: str = "ready", keyword: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    """列出曲库中的歌曲。"""
    async with db_session() as s:
        q = sa.select(Song)
        if source:
            q = q.where(Song.source == source)
        if status:
            q = q.where(Song.status == status)
        if keyword:
            q = q.where(
                sa.or_(Song.title.contains(keyword), Song.artist.contains(keyword))
            )
        q = q.order_by(Song.heat.desc()).limit(limit)
        rows = (await s.execute(q)).scalars().all()
        songs = [
            {
                "song_id": r.id, "title": r.title, "artist": r.artist or "",
                "source": r.source, "heat": r.heat, "status": r.status,
                "duration": r.duration,
            }
            for r in rows
        ]
        return {"songs": songs, "total": len(songs)}


# ──────────────────────────────────────────────
# 构建注册表
# ──────────────────────────────────────────────

def create_tool_registry() -> ToolRegistry:
    """创建并注册所有工具。"""
    registry = ToolRegistry()

    # --- 音乐搜索与下载 ---
    registry.register(ToolDef(
        name="search_songs",
        description="搜索歌曲，返回歌曲列表（含 source_id/title/artist/heat）。用于发现和选择歌曲。",
        parameters={
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "搜索关键词，如歌手名、歌名"},
                "source": {"type": "string", "enum": ["netease", "local"], "default": "netease"},
                "limit": {"type": "integer", "default": 10, "description": "返回数量上限"},
            },
            "required": ["keyword"],
        },
        handler=_search_songs,
    ))

    registry.register(ToolDef(
        name="get_hot_songs",
        description="获取热门歌曲/排行榜。用于做热歌专题、排行榜合集。返回按热度排序的歌曲列表。",
        parameters={
            "type": "object",
            "properties": {
                "source": {"type": "string", "enum": ["netease"], "default": "netease"},
                "limit": {"type": "integer", "default": 20},
            },
        },
        handler=_get_hot_songs,
    ))

    registry.register(ToolDef(
        name="download_song",
        description="下载单首歌曲（音频+歌词）。需要提供 source_id（从搜索结果获取）。如果已下载则直接返回。",
        parameters={
            "type": "object",
            "properties": {
                "source_id": {"type": "string", "description": "歌曲在源平台的 ID"},
                "source": {"type": "string", "enum": ["netease"], "default": "netease"},
                "title": {"type": "string", "description": "歌曲标题"},
                "artist": {"type": "string", "description": "歌手名"},
            },
            "required": ["source_id", "title"],
        },
        handler=_download_song,
    ))

    # --- 缓存查询 ---
    registry.register(ToolDef(
        name="check_song_cache",
        description="查询本地曲库中已缓存的歌曲。用于判断哪些歌曲已有音频+歌词，无需重复下载。",
        parameters={
            "type": "object",
            "properties": {
                "source_ids": {
                    "type": "array", "items": {"type": "string"},
                    "description": "要检查的 source_id 列表",
                },
                "keyword": {"type": "string", "description": "按标题/歌手模糊搜索"},
                "source": {"type": "string", "default": "netease"},
            },
        },
        handler=_check_song_cache,
    ))

    registry.register(ToolDef(
        name="check_clip_cache",
        description="查询已有合成片段（视频）。每首歌对 (ratio, mode) 唯一，查到的即最终产物，可直接复用。",
        parameters={
            "type": "object",
            "properties": {
                "song_ids": {
                    "type": "array", "items": {"type": "string"},
                    "description": "要检查的 song_id 列表",
                },
                "ratio": {"type": "string", "enum": ["16:9", "9:16"], "default": "16:9"},
                "mode": {"type": "string", "enum": ["full", "high_chorus"], "default": "full"},
            },
        },
        handler=_check_clip_cache,
    ))

    # --- 视频合成 ---
    registry.register(ToolDef(
        name="render_clip",
        description="将一首歌曲合成为音乐视频片段（音频+动态背景+歌词字幕）。提交任务后等待完成。",
        parameters={
            "type": "object",
            "properties": {
                "song_id": {"type": "string", "description": "歌曲 ID（本地数据库的 song_id）"},
                "ratio": {"type": "string", "enum": ["16:9", "9:16"], "default": "16:9"},
                "mode": {"type": "string", "enum": ["full", "high_chorus"], "default": "full",
                         "description": "full=完整播放, high_chorus=截取高潮"},
                "wallpaper_id": {"type": "string", "description": "壁纸 ID（可选，不填则随机）"},
            },
            "required": ["song_id"],
        },
        handler=_render_clip,
    ))

    # --- 混排拼接 ---
    registry.register(ToolDef(
        name="create_mix_project",
        description="将多个已合成的视频片段拼接成一个长视频。按 clip_ids 顺序拼接。",
        parameters={
            "type": "object",
            "properties": {
                "clip_ids": {
                    "type": "array", "items": {"type": "string"},
                    "description": "按顺序排列的 clip_id 列表",
                },
                "name": {"type": "string", "description": "长视频标题"},
                "ratio": {"type": "string", "enum": ["16:9", "9:16"], "default": "16:9"},
                "transition": {
                    "type": "string", "enum": ["xfade", "fade", "none"],
                    "default": "xfade", "description": "转场类型",
                },
                "transition_duration": {
                    "type": "number", "default": 0.5,
                    "description": "转场时长（秒）",
                },
            },
            "required": ["clip_ids"],
        },
        handler=_create_mix_project,
    ))

    # --- 发布素材生成（一键生成发布信息 + 封面，为多平台发布做准备）---
    registry.register(ToolDef(
        name="generate_publish_info",
        description=(
            "为已合成的混排项目一键生成发布信息（视频标题、简介、标签），"
            "由专门优化过的文案模型生成，质量比自己直接写更高，且自动落库。"
            "应在 create_mix_project 之后调用。传入 create_mix_project 返回的 project_id。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "project_id": {
                    "type": "string",
                    "description": "混排项目 ID（create_mix_project 返回的 project_id）",
                },
            },
            "required": ["project_id"],
        },
        handler=_generate_publish_info,
    ))

    registry.register(ToolDef(
        name="generate_cover",
        description=(
            "为已合成的混排项目一键生成封面图（横屏1920x1080、竖屏1080x1920、4:3共三版），"
            "由各片段视频截图自动拼图，自动落库。要求项目已有合成好的片段。"
            "应在 create_mix_project 之后调用。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "project_id": {
                    "type": "string",
                    "description": "混排项目 ID（create_mix_project 返回的 project_id）",
                },
            },
            "required": ["project_id"],
        },
        handler=_generate_cover,
    ))

    # --- 一键发布（把生成好的视频+发布素材发布到视频平台）---
    registry.register(ToolDef(
        name="publish_video",
        description=(
            "一键发布已合成的混排视频到视频平台（当前支持 bilibili 哔哩哔哩）。"
            "会通过浏览器自动化上传视频，并自动填写标题/描述/标签、上传封面、点击投稿。"
            "发布素材（标题/简介/标签/封面）自动从项目已生成内容读取。"
            "前置：项目已 create_mix_project；账号已在前端发布页面扫码登录。"
            "由于涉及上传+审核，耗时可能 3~10 分钟。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "project_id": {
                    "type": "string",
                    "description": "混排项目 ID（create_mix_project 返回的 project_id）",
                },
                "platform": {
                    "type": "string", "enum": ["bilibili"], "default": "bilibili",
                    "description": "目标平台",
                },
                "account": {
                    "type": "string", "default": "main",
                    "description": "账号标识（多账号矩阵时区分），默认 main",
                },
                "headless": {
                    "type": "boolean", "default": True,
                    "description": "是否无头模式（true=后台，false=显示浏览器窗口便于排查）",
                },
            },
            "required": ["project_id"],
        },
        handler=_publish_video,
    ))

    # --- 资源查询 ---
    registry.register(ToolDef(
        name="list_wallpapers",
        description="列出可用的动态壁纸素材。用于选择合适的背景。",
        parameters={
            "type": "object",
            "properties": {
                "theme": {"type": "string", "description": "按主题筛选"},
                "limit": {"type": "integer", "default": 20},
            },
        },
        handler=_list_wallpapers,
    ))

    registry.register(ToolDef(
        name="list_songs",
        description="列出本地曲库中的歌曲（已下载的）。用于了解已有素材。",
        parameters={
            "type": "object",
            "properties": {
                "source": {"type": "string", "description": "音乐源筛选"},
                "status": {"type": "string", "default": "ready"},
                "keyword": {"type": "string", "description": "标题/歌手模糊搜索"},
                "limit": {"type": "integer", "default": 50},
            },
        },
        handler=_list_songs,
    ))

    return registry


# 全局单例
tool_registry = create_tool_registry()
