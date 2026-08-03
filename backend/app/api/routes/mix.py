"""混排项目路由。"""
from __future__ import annotations

import json
from typing import Any, Optional

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.models import MixItem, MixProject
from app.models.job import JOB_RENDER_MIX
from app.schemas import MixProjectCreate, Ok
from app.tasks import task_manager

router = APIRouter(prefix="/mix", tags=["mix"])


def _serialize(p: MixProject, include_items: bool = False) -> dict[str, Any]:
    out = {
        "id": p.id,
        "name": p.name,
        "ratio": p.ratio,
        "rule": json.loads(p.rule_json) if p.rule_json else {},
        "output_path": p.output_path,
        "total_duration": p.total_duration,
        "clip_count": p.clip_count,
        "status": p.status,
        "error": p.error,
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
    return _serialize(p, include_items=True)


@router.post("/{pid}/render")
async def trigger_render(pid: str, session: AsyncSession = Depends(DbSession)) -> dict:
    p = await session.get(MixProject, pid)
    if not p:
        raise HTTPException(404, "项目不存在")
    job_id = await task_manager.submit(JOB_RENDER_MIX, {"project_id": pid})
    return {"job_id": job_id, "ok": True}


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
