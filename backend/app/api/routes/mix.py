"""混排项目路由。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.core.config import settings
from app.models import Clip, MixItem, MixProject
from app.models.job import JOB_LLM_AUTO_MIX, JOB_RENDER_MIX
from app.schemas import MixProjectCreate, Ok
from app.tasks import task_manager

router = APIRouter(prefix="/mix", tags=["mix"])


def _resolve_local_path(rel_or_abs: str | None) -> str | None:
    """把相对路径解析为本地绝对路径（用于前后端同机时直接打开）。"""
    if not rel_or_abs:
        return None
    p = Path(rel_or_abs)
    if not p.is_absolute():
        p = (settings.media_dir / p).resolve()
    return str(p) if p.exists() else str(p)


def _serialize(p: MixProject, include_items: bool = False) -> dict[str, Any]:
    out = {
        "id": p.id,
        "name": p.name,
        "ratio": p.ratio,
        "rule": json.loads(p.rule_json) if p.rule_json else {},
        "output_path": p.output_path,
        "output_local_path": _resolve_local_path(p.output_path),
        "total_duration": p.total_duration,
        "clip_count": p.clip_count,
        "status": p.status,
        "error": p.error,
        "publish_title": p.publish_title,
        "publish_description": p.publish_description,
        "publish_tags": json.loads(p.publish_tags_json) if p.publish_tags_json else [],
        "cover_landscape_path": p.cover_landscape_path,
        "cover_landscape_local_path": _resolve_local_path(p.cover_landscape_path),
        "cover_portrait_path": p.cover_portrait_path,
        "cover_portrait_local_path": _resolve_local_path(p.cover_portrait_path),
        "cover_ratio_4_3_path": p.cover_ratio_4_3_path,
        "cover_ratio_4_3_local_path": _resolve_local_path(p.cover_ratio_4_3_path),
        "cover_label_mode": p.cover_label_mode or "title_artist",
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }
    if include_items:
        out["items"] = [
            {
                "id": it.id,
                "clip_id": it.clip_id,
                "order": it.order,
                "transition": it.transition,
                "note": it.note,
            }
            for it in (p.items or [])
        ]
    return out


@router.get("")
async def list_projects(
    status: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(DbSession),
):
    q = select(MixProject)
    cq = select(sa.func.count(MixProject.id))
    if status:
        q, cq = q.where(MixProject.status == status), cq.where(MixProject.status == status)
    total = (await session.execute(cq)).scalar() or 0
    q = q.order_by(MixProject.created_at.desc()).limit(page_size).offset((page - 1) * page_size)
    items = (await session.execute(q)).scalars().all()
    return {
        "items": [_serialize(p) for p in items],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/{pid}")
async def get_project(pid: str, session: AsyncSession = Depends(DbSession)) -> dict:
    p = await session.get(MixProject, pid)
    if not p:
        raise HTTPException(404, "项目不存在")
    return _serialize(p, include_items=True)


@router.post("")
async def create_project(
    body: MixProjectCreate, session: AsyncSession = Depends(DbSession)
) -> dict:
    p = MixProject(
        name=body.name,
        ratio=body.ratio,
        rule_json=body.rule.model_dump_json(),
        status="draft",
    )
    session.add(p)
    await session.commit()
    await session.refresh(p)
    return _serialize(p, include_items=True)


@router.post("/{pid}/render")
async def trigger_render(pid: str, session: AsyncSession = Depends(DbSession)) -> dict:
    p = await session.get(MixProject, pid)
    if not p:
        raise HTTPException(404, "项目不存在")
    job_id = await task_manager.submit(JOB_RENDER_MIX, {"project_id": pid})
    return {"job_id": job_id, "ok": True}


class AutoMixCreate(BaseModel):
    """AI 自动混排参数：数量必填，需求描述选填。"""
    count: int = Field(10, ge=2, le=100, description="要选的歌曲数量")
    prompt: Optional[str] = Field(None, max_length=500, description="需求描述（选填）")
    ratio: str = Field("16:9", pattern="^(16:9|9:16)$")
    transition: str = Field("xfade", pattern="^(xfade|fade|none)$")
    transition_duration: float = Field(0.5, ge=0, le=3)
    auto_render: bool = Field(True, description="选好后自动提交合成任务")


@router.post("/auto-create")
async def auto_create(body: AutoMixCreate, session: AsyncSession = Depends(DbSession)) -> dict:
    """AI 自动混排：按数量/需求描述让 LLM 选歌，建项目并生成标题/简介/标签。

    后台任务执行（LLM 多次调用 + 可能的合成耗时），进度走现有 SSE 通道。
    """
    ready = (
        await session.execute(
            select(sa.func.count(Clip.id))
            .where(Clip.status == "ready")
            .where(Clip.path.isnot(None))
            .where(Clip.ratio == body.ratio)
        )
    ).scalar() or 0
    if ready == 0:
        raise HTTPException(
            400, f"本地曲库没有 {body.ratio} 的已就绪片段，请先在「曲库」导入歌曲并在「片段」合成"
        )
    job_id = await task_manager.submit(JOB_LLM_AUTO_MIX, body.model_dump())
    return {"job_id": job_id, "ok": True}


@router.post("/suggest-name")
async def suggest_name(body: dict) -> dict:
    """按规则 dry-run 选片后，用 LLM 生成项目名（不落库）。

    body: 完整 rule（同 MixProject.rule_json 结构），与 /preview 一致，
    随机排序也用固定 seed，保证起名依据的歌单和预览一致。
    """
    from app.db.session import db_session
    from app.services.mix import MixRule, generate_mix_name, select_clips

    rule = MixRule.from_dict(body or {})
    async with db_session() as session:
        selected = await select_clips(session, rule, seed=12345)
        songs = [
            {"title": sel.song.title, "artist": sel.song.artist, "style": sel.song.style}
            for sel in selected
        ]

    suggestion = await generate_mix_name(songs)
    out: dict[str, Any] = {"name": suggestion.name, "count": suggestion.count}
    if suggestion.error:
        out["warning"] = suggestion.error
    return out


@router.post("/preview")
async def preview_selection(body: dict) -> dict:
    """dry-run 预览：按规则返回将选中的片段，不实际拼接。

    body: 完整 rule（同 MixProject.rule_json 结构）
    """
    from app.db.session import db_session
    from app.services.mix import MixRule, select_clips

    rule = MixRule.from_dict(body or {})
    # 用独立 session 完成查询并立刻提取所需字段，避免 ORM 对象跨 session
    async with db_session() as session:
        selected = await select_clips(session, rule, seed=12345)
        # 在 session 内提取纯数据
        items = [
            {
                "order": sel.order,
                "clip_id": sel.clip.id,
                "song_id": sel.song.id,
                "title": sel.song.title,
                "artist": sel.song.artist,
                "ratio": sel.clip.ratio,
                "duration": sel.clip.duration,
                "transition": sel.transition,
            }
            for sel in selected
        ]
    # 基于已提取数据计算总时长
    total = sum(it["duration"] or 0 for it in items)
    n_trans = sum(1 for it in items if it["transition"] != "none")
    total = max(0.0, total - n_trans * rule.transition_duration)
    return {
        "items": items,
        "count": len(items),
        "total_duration": total,
        "transition": rule.transition,
        "transition_duration": rule.transition_duration,
    }


@router.post("/{pid}/preview")
async def preview_project(pid: str) -> dict:
    """针对已存在项目的预览。"""
    from app.db.session import db_session
    from app.services.mix import MixRule, select_clips

    async with db_session() as session:
        p = await session.get(MixProject, pid)
        if not p:
            raise HTTPException(404, "项目不存在")
        rule_dict = json.loads(p.rule_json) if p.rule_json else {}
        rule = MixRule.from_dict(rule_dict)
        if not rule.ratio:
            rule.ratio = p.ratio
        selected = await select_clips(session, rule, seed=hash(pid) & 0xFFFFFFFF)
        items = [
            {
                "order": sel.order,
                "clip_id": sel.clip.id,
                "song_id": sel.song.id,
                "title": sel.song.title,
                "artist": sel.song.artist,
                "ratio": sel.clip.ratio,
                "duration": sel.clip.duration,
                "transition": sel.transition,
            }
            for sel in selected
        ]
    total = sum(it["duration"] or 0 for it in items)
    n_trans = sum(1 for it in items if it["transition"] != "none")
    total = max(0.0, total - n_trans * rule.transition_duration)
    return {
        "items": items,
        "count": len(items),
        "total_duration": total,
    }


@router.patch("/{pid}")
async def update_project(
    pid: str, body: dict, session: AsyncSession = Depends(DbSession)
) -> dict:
    """更新项目（名称 / 规则）。

    body:
      - name (可选)
      - rule (可选): 完整 rule 字典
    """
    p = await session.get(MixProject, pid)
    if not p:
        raise HTTPException(404, "项目不存在")
    if "name" in body and body["name"]:
        p.name = body["name"]
    if "rule" in body and body["rule"]:
        p.rule_json = json.dumps(body["rule"], ensure_ascii=False)
    await session.commit()
    await session.refresh(p)
    return _serialize(p, include_items=True)


@router.patch("/{pid}/items")
async def reorder_items(
    pid: str, items: list[dict], session: AsyncSession = Depends(DbSession)
) -> dict:
    """更新项目内片段顺序/转场。"""
    p = await session.get(MixProject, pid)
    if not p:
        raise HTTPException(404, "项目不存在")
    for it in items:
        item = await session.get(MixItem, it["item_id"])
        if item and item.project_id == pid:
            if "order" in it:
                item.order = it["order"]
            if "transition" in it:
                item.transition = it["transition"]
    await session.commit()
    return {"ok": True}


@router.delete("/{pid}", response_model=Ok)
async def delete_project(pid: str, session: AsyncSession = Depends(DbSession)) -> Ok:
    p = await session.get(MixProject, pid)
    if not p:
        raise HTTPException(404, "项目不存在")
    await session.delete(p)
    await session.commit()
    return Ok(message="已删除")
