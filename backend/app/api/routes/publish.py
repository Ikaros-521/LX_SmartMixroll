"""发布素材生成路由：AI 发布信息 + 封面拼图。

挂在 /api/v1/mix/{pid}/... 下，与混排项目紧耦合。
所有耗时操作（LLM 调用、ffmpeg 截图、Pillow 拼图）都走 TaskManager 异步执行，
返回 job_id 给前端，进度通过现有 SSE 通道推送。
"""
from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.models import MixProject
from app.models.job import JOB_GENERATE_COVER, JOB_GENERATE_PUBLISH_INFO
from app.services.publish.cover_builder import COVER_LABEL_MODES
from app.tasks import task_manager

router = APIRouter(prefix="/mix", tags=["publish"])


class PublishInfoUpdate(BaseModel):
    """手动编辑发布信息。"""
    title: Optional[str] = Field(None, max_length=256)
    description: Optional[str] = Field(None, max_length=2000)
    tags: Optional[list[str]] = Field(None, max_length=20)


class CoverTriggerBody(BaseModel):
    """生成封面的可选参数。"""
    label_mode: Optional[str] = Field(
        None, description='封面每格文字模式: "title_artist"(歌名+歌手,默认) / "title"(仅歌名)'
    )


@router.post("/{pid}/publish-info")
async def trigger_publish_info(pid: str, session: AsyncSession = Depends(DbSession)) -> dict:
    """一键生成标题/简介/标签（异步任务）。"""
    p = await session.get(MixProject, pid)
    if not p:
        raise HTTPException(404, "项目不存在")
    job_id = await task_manager.submit(JOB_GENERATE_PUBLISH_INFO, {"project_id": pid})
    return {"job_id": job_id, "ok": True}


@router.post("/{pid}/cover")
async def trigger_cover(
    pid: str,
    body: Optional[CoverTriggerBody] = None,
    session: AsyncSession = Depends(DbSession),
) -> dict:
    """一键生成横屏/竖屏/4:3 封面（异步任务）。

    body.label_mode 可选：传了就持久化到项目（后续重新生成、渲染片头沿用）。
    """
    p = await session.get(MixProject, pid)
    if not p:
        raise HTTPException(404, "项目不存在")
    if body and body.label_mode:
        if body.label_mode not in COVER_LABEL_MODES:
            raise HTTPException(400, f"无效的封面文字模式: {body.label_mode}")
        p.cover_label_mode = body.label_mode
        await session.commit()
    job_id = await task_manager.submit(JOB_GENERATE_COVER, {"project_id": pid})
    return {"job_id": job_id, "ok": True}


@router.patch("/{pid}/publish")
async def update_publish_info(
    pid: str, body: PublishInfoUpdate, session: AsyncSession = Depends(DbSession)
) -> dict:
    """手动编辑发布信息（直接落库）。"""
    p = await session.get(MixProject, pid)
    if not p:
        raise HTTPException(404, "项目不存在")
    if body.title is not None:
        p.publish_title = body.title.strip() or None
    if body.description is not None:
        p.publish_description = body.description.strip() or None
    if body.tags is not None:
        # 规整：去空白、去重、限 12 个
        seen: set[str] = set()
        clean: list[str] = []
        for t in body.tags:
            ts = str(t).strip()
            if ts and ts not in seen:
                seen.add(ts)
                clean.append(ts)
        p.publish_tags_json = json.dumps(clean[:12], ensure_ascii=False) if clean else None
    await session.commit()
    return {
        "ok": True,
        "publish_title": p.publish_title,
        "publish_description": p.publish_description,
        "publish_tags": json.loads(p.publish_tags_json) if p.publish_tags_json else [],
    }


@router.delete("/{pid}/cover")
async def remove_cover(pid: str, session: AsyncSession = Depends(DbSession)) -> dict:
    """清除已生成的封面（仅清数据库引用，不删物理文件）。"""
    p = await session.get(MixProject, pid)
    if not p:
        raise HTTPException(404, "项目不存在")
    p.cover_landscape_path = None
    p.cover_portrait_path = None
    p.cover_ratio_4_3_path = None
    await session.commit()
    return {"ok": True}
