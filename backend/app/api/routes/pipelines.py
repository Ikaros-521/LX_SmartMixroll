"""流水线模板路由：CRUD + 一键执行。"""
from __future__ import annotations

import json
from typing import Any, Optional

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.models import Pipeline
from app.models.job import JOB_PIPELINE
from app.tasks import task_manager

router = APIRouter(prefix="/pipelines", tags=["pipelines"])


def _serialize(p: Pipeline) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "description": p.description,
        "config": json.loads(p.config_json) if p.config_json else {},
        "last_run_id": p.last_run_id,
        "last_run_at": p.last_run_at,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


def _validate_config(config: dict) -> dict:
    """校验并补全流水线配置。"""
    if not config.get("keyword"):
        raise HTTPException(400, "config.keyword 必填")
    if not config.get("source"):
        config["source"] = "netease"
    config.setdefault("crawl_limit", 5)
    config.setdefault("ratio", "16:9")
    config.setdefault("mode", "full")
    config.setdefault("skip_existing_render", True)
    if config["ratio"] not in ("16:9", "9:16"):
        raise HTTPException(400, "config.ratio 必须是 16:9 或 9:16")
    if config["mode"] not in ("full", "high_chorus"):
        raise HTTPException(400, "config.mode 必须是 full 或 high_chorus")
    mix = config.get("mix") or {}
    mix.setdefault("transition", "xfade")
    mix.setdefault("transition_duration", 0.5)
    mix.setdefault("sort", "heat_desc")
    config["mix"] = mix
    return config


@router.get("")
async def list_pipelines(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(DbSession),
):
    q = select(Pipeline).order_by(Pipeline.created_at.desc())
    cq = select(sa.func.count(Pipeline.id))
    total = (await session.execute(cq)).scalar() or 0
    q = q.limit(page_size).offset((page - 1) * page_size)
    items = (await session.execute(q)).scalars().all()
    return {
        "items": [_serialize(p) for p in items],
        "total": total, "page": page, "page_size": page_size,
    }


@router.get("/{pid}")
async def get_pipeline(pid: str, session: AsyncSession = Depends(DbSession)) -> dict:
    p = await session.get(Pipeline, pid)
    if not p:
        raise HTTPException(404, "流水线不存在")
    return _serialize(p)


@router.post("")
async def create_pipeline(
    body: dict, session: AsyncSession = Depends(DbSession)
) -> dict:
    """创建流水线模板。

    body: { name, description?, config: {keyword, source, crawl_limit, ratio, mode, mix:{...}} }
    """
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "name 必填")
    config = _validate_config(body.get("config") or {})
    p = Pipeline(
        name=name,
        description=body.get("description"),
        config_json=json.dumps(config, ensure_ascii=False),
    )
    session.add(p)
    await session.commit()
    await session.refresh(p)
    return _serialize(p)


@router.patch("/{pid}")
async def update_pipeline(
    pid: str, body: dict, session: AsyncSession = Depends(DbSession)
) -> dict:
    p = await session.get(Pipeline, pid)
    if not p:
        raise HTTPException(404, "流水线不存在")
    if "name" in body and body["name"]:
        p.name = body["name"]
    if "description" in body:
        p.description = body["description"]
    if "config" in body and body["config"]:
        config = _validate_config(body["config"])
        p.config_json = json.dumps(config, ensure_ascii=False)
    await session.commit()
    await session.refresh(p)
    return _serialize(p)


@router.post("/{pid}/run")
async def run_pipeline(
    pid: str, session: AsyncSession = Depends(DbSession)
) -> dict:
    """一键执行流水线。返回 job_id。"""
    p = await session.get(Pipeline, pid)
    if not p:
        raise HTTPException(404, "流水线不存在")
    job_id = await task_manager.submit(JOB_PIPELINE, {"pipeline_id": pid})
    return {"job_id": job_id, "ok": True}


@router.delete("/{pid}")
async def delete_pipeline(
    pid: str, session: AsyncSession = Depends(DbSession)
) -> dict:
    p = await session.get(Pipeline, pid)
    if not p:
        raise HTTPException(404, "流水线不存在")
    await session.delete(p)
    await session.commit()
    return {"ok": True}
