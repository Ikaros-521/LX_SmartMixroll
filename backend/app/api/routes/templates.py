"""模板路由。"""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.models import Template
from app.schemas import Ok, TemplateCreate, TemplateUpdate

router = APIRouter(prefix="/templates", tags=["templates"])


def _serialize(t: Template) -> dict[str, Any]:
    return {
        "id": t.id,
        "name": t.name,
        "description": t.description,
        "ratios": json.loads(t.ratios) if t.ratios else [],
        "layout": json.loads(t.layout_json) if t.layout_json else {},
        "transitions": json.loads(t.transitions_json) if t.transitions_json else None,
        "is_default": t.is_default,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


@router.get("")
async def list_templates(session: AsyncSession = Depends(DbSession)) -> dict:
    items = (await session.execute(select(Template).order_by(Template.name))).scalars().all()
    return {"items": [_serialize(t) for t in items]}


@router.get("/{tid}")
async def get_template(tid: str, session: AsyncSession = Depends(DbSession)) -> dict:
    t = await session.get(Template, tid)
    if not t:
        raise HTTPException(404, "模板不存在")
    return _serialize(t)


@router.post("")
async def create_template(
    body: TemplateCreate, session: AsyncSession = Depends(DbSession)
) -> dict:
    # 若标记为默认，先清除其他默认
    if body.is_default:
        await session.execute(
            select(Template).where(Template.is_default == True)  # noqa: E712
        )
        existing = (
            await session.execute(select(Template).where(Template.is_default == True))  # noqa: E712
        ).scalars().all()
        for t in existing:
            t.is_default = False

    t = Template(
        name=body.name,
        description=body.description,
        ratios=json.dumps(body.ratios, ensure_ascii=False),
        layout_json=json.dumps(body.layout, ensure_ascii=False),
        ass_template=body.ass_template,
        transitions_json=json.dumps(body.transitions) if body.transitions else None,
        is_default=body.is_default,
    )
    session.add(t)
    await session.commit()
    return _serialize(t)


@router.patch("/{tid}")
async def update_template(
    tid: str, body: TemplateUpdate, session: AsyncSession = Depends(DbSession)
) -> dict:
    t = await session.get(Template, tid)
    if not t:
        raise HTTPException(404, "模板不存在")
    data = body.model_dump(exclude_unset=True)
    if "ratios" in data and data["ratios"] is not None:
        data["ratios"] = json.dumps(data["ratios"], ensure_ascii=False)
    if "layout" in data and data["layout"] is not None:
        data["layout_json"] = json.dumps(data["layout"], ensure_ascii=False)
        del data["layout"]
    if "transitions" in data and data["transitions"] is not None:
        data["transitions_json"] = json.dumps(data["transitions"], ensure_ascii=False)
        del data["transitions"]
    for k, v in data.items():
        setattr(t, k, v)
    await session.commit()
    return _serialize(t)


@router.delete("/{tid}", response_model=Ok)
async def delete_template(tid: str, session: AsyncSession = Depends(DbSession)) -> Ok:
    t = await session.get(Template, tid)
    if not t:
        raise HTTPException(404, "模板不存在")
    await session.delete(t)
    await session.commit()
    return Ok(message="已删除")
