"""Agent 编排 API：会话管理 + 流式对话 + 卡片交互。

会话模式:
  GET  /sessions/{sid}/stream   SSE 流式对话
  POST /sessions/{sid}/messages 发送用户消息
  POST /sessions/{sid}/cards/{cid}  响应交互卡片
  POST /sessions/{sid}/cancel   取消当前执行

兼容模式（一次性执行）:
  POST /sessions/{sid}/run      提交 JOB_AGENT 任务（兼容旧版）
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.core.logging import get_logger
from app.models import AgentMessage, AgentSession, VideoProgram
from app.models.job import JOB_AGENT
from app.services.agent.orchestrator import (
    ConversationOrchestrator,
    _active_orchestrators,
    get_orchestrator,
    remove_orchestrator,
)
from app.tasks import task_manager

logger = get_logger(__name__)
router = APIRouter(prefix="/agent", tags=["agent"])


# ═══════════════════════════════════════════
# 序列化
# ═══════════════════════════════════════════

def _serialize_session(s: AgentSession) -> dict[str, Any]:
    return {
        "id": s.id,
        "title": s.title,
        "goal": s.goal,
        "ratio": s.ratio,
        "mode": s.mode,
        "status": s.status,
        "error": s.error,
        "result_json": s.result_json,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "updated_at": s.updated_at.isoformat() if s.updated_at else None,
    }


def _serialize_message(m: AgentMessage) -> dict[str, Any]:
    return {
        "id": m.id,
        "session_id": m.session_id,
        "seq": m.seq,
        "role": m.role,
        "content": m.content,
        "reasoning_content": getattr(m, "reasoning_content", None),
        "tool_calls_json": m.tool_calls_json,
        "tool_call_id": m.tool_call_id,
        "tool_status": m.tool_status,
        "card_id": m.card_id,
        "card_type": m.card_type,
        "card_data_json": m.card_data_json,
        "card_response_json": m.card_response_json,
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


def _serialize_program(vp: VideoProgram) -> dict[str, Any]:
    return {
        "id": vp.id,
        "agent_session_id": vp.agent_session_id,
        "title": vp.title,
        "description": vp.description,
        "tags": json.loads(vp.tags_json) if vp.tags_json else [],
        "cover_prompt": vp.cover_prompt,
        "program": json.loads(vp.program_json) if vp.program_json else [],
        "ratio": vp.ratio,
        "mix_project_id": vp.mix_project_id,
        "output_path": vp.output_path,
        "total_duration": vp.total_duration,
        "status": vp.status,
        "error": vp.error,
        "created_at": vp.created_at.isoformat() if vp.created_at else None,
        "updated_at": vp.updated_at.isoformat() if vp.updated_at else None,
    }


# ═══════════════════════════════════════════
# Session CRUD
# ═══════════════════════════════════════════

@router.post("/sessions")
async def create_session(
    body: dict, session: AsyncSession = Depends(DbSession),
) -> dict:
    """创建 Agent 会话并启动后台对话。"""
    goal = (body.get("goal") or "").strip()
    if not goal:
        raise HTTPException(400, "goal 必填")

    title = goal[:50]
    ratio = body.get("ratio", "16:9")
    mode = body.get("mode", "full")

    s = AgentSession(title=title, goal=goal, ratio=ratio, mode=mode, status="running")
    session.add(s)
    await session.commit()
    await session.refresh(s)
    session_id = s.id

    # 启动后台 orchestrator 并发送第一条消息
    orchestrator = ConversationOrchestrator(session_id)
    await orchestrator.start()
    await orchestrator.send_message(goal)

    return {
        "session": _serialize_session(s),
        "ok": True,
    }


@router.get("/sessions")
async def list_sessions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = Query(None),
    session: AsyncSession = Depends(DbSession),
):
    q = select(AgentSession).order_by(AgentSession.created_at.desc())
    cq = select(sa.func.count(AgentSession.id))
    if status:
        q = q.where(AgentSession.status == status)
        cq = cq.where(AgentSession.status == status)
    total = (await session.execute(cq)).scalar() or 0
    q = q.limit(page_size).offset((page - 1) * page_size)
    items = (await session.execute(q)).scalars().all()
    return {
        "items": [_serialize_session(s) for s in items],
        "total": total, "page": page, "page_size": page_size,
    }


@router.get("/sessions/{sid}")
async def get_session(
    sid: str, session: AsyncSession = Depends(DbSession),
) -> dict:
    s = await session.get(AgentSession, sid)
    if not s:
        raise HTTPException(404, "会话不存在")

    # 检查 orchestrator 状态
    orch = get_orchestrator(sid)
    actual_status = s.status

    if orch:
        if orch.is_waiting_card:
            actual_status = "waiting_card"
        elif orch.is_running:
            actual_status = "running"
    else:
        # 无活跃 orchestrator 但 DB 仍是 running/waiting_card → 僵尸态
        # （后端重启后内存 registry 丢失，或会话中途异常退出）。
        # 校正为已取消，避免前端误判为「进行中」而一直转圈/连不上流。
        if s.status in ("running", "waiting_card"):
            actual_status = "cancelled"
            s.status = "cancelled"
            await session.commit()

    result = _serialize_session(s)
    result["status"] = actual_status
    result["is_active"] = orch is not None and orch.is_running
    result["is_waiting_card"] = orch is not None and orch.is_waiting_card
    result["current_card_id"] = orch.current_card_id if orch else None
    return result


@router.delete("/sessions/{sid}")
async def delete_session(
    sid: str, session: AsyncSession = Depends(DbSession),
) -> dict:
    s = await session.get(AgentSession, sid)
    if not s:
        raise HTTPException(404, "会话不存在")

    # 取消活跃的 orchestrator（容错：即使取消失败/超时也要把残留数据删掉）
    orch = get_orchestrator(sid)
    if orch:
        try:
            await asyncio.wait_for(orch.cancel(), timeout=8.0)
        except asyncio.TimeoutError:
            logger.warning("删除会话 %s：orchestrator 取消超时，强制移除", sid)
        except Exception as e:
            logger.warning("删除会话 %s：orchestrator 取消异常 %s，继续删除", sid, e)
        finally:
            # 兜底：确保从内存 registry 移除，不留僵尸引用
            remove_orchestrator(sid)

    await session.delete(s)
    await session.commit()
    return {"ok": True}


# ═══════════════════════════════════════════
# 消息
# ═══════════════════════════════════════════

@router.get("/sessions/{sid}/messages")
async def list_messages(
    sid: str,
    session: AsyncSession = Depends(DbSession),
):
    """获取会话的消息历史。"""
    q = (
        select(AgentMessage)
        .where(AgentMessage.session_id == sid)
        .order_by(AgentMessage.seq.asc())
        .limit(200)
    )
    rows = (await session.execute(q)).scalars().all()
    return {"items": [_serialize_message(m) for m in rows]}


@router.post("/sessions/{sid}/messages")
async def send_message(
    sid: str,
    body: dict,
    session: AsyncSession = Depends(DbSession),
) -> dict:
    """发送用户消息到活跃会话。"""
    content = (body.get("content") or "").strip()
    if not content:
        raise HTTPException(400, "content 必填")

    s = await session.get(AgentSession, sid)
    if not s:
        raise HTTPException(404, "会话不存在")

    # 如果 orchestrator 不在运行，启动它
    orch = get_orchestrator(sid)
    if not orch or not orch.is_running:
        orch = ConversationOrchestrator(sid)
        await orch.start()

    # 保存用户消息
    msgs = (await session.execute(
        select(sa.func.count(AgentMessage.id)).where(AgentMessage.session_id == sid)
    )).scalar() or 0

    msg = AgentMessage(
        session_id=sid, seq=msgs + 1, role="user", content=content,
    )
    session.add(msg)
    s.status = "running"
    await session.commit()

    # 发送到 orchestrator
    await orch.send_message(content)

    return {"ok": True, "message": _serialize_message(msg)}


@router.post("/sessions/{sid}/cards/{card_id}")
async def respond_card(
    sid: str,
    card_id: str,
    body: dict,
    session: AsyncSession = Depends(DbSession),
) -> dict:
    """响应用户对交互卡片的操作。

    body:
      action: "confirm" | "reject" | "select" | "cancel"
      selected: [...]     (for select action)
      edits: {...}        (optional edits)
    """
    s = await session.get(AgentSession, sid)
    if not s:
        raise HTTPException(404, "会话不存在")

    orch = get_orchestrator(sid)
    if not orch:
        raise HTTPException(400, "会话没有活跃的 orchestrator")
    if not orch.is_waiting_card:
        raise HTTPException(400, "当前没有等待响应的卡片")

    response = {
        "action": body.get("action", "confirm"),
        "selected": body.get("selected"),
        "edits": body.get("edits"),
    }

    # 保存卡片响应消息
    msgs_count = (await session.execute(
        select(sa.func.count(AgentMessage.id)).where(AgentMessage.session_id == sid)
    )).scalar() or 0

    msg = AgentMessage(
        session_id=sid, seq=msgs_count + 1,
        role="user", card_id=card_id,
        card_response_json=json.dumps(response, ensure_ascii=False),
        content=f"卡片响应: {response['action']}",
    )
    session.add(msg)
    await session.commit()

    await orch.respond_card(card_id, response)
    return {"ok": True}


@router.post("/sessions/{sid}/cancel")
async def cancel_session(
    sid: str,
    session: AsyncSession = Depends(DbSession),
) -> dict:
    """取消当前会话执行。"""
    s = await session.get(AgentSession, sid)
    if not s:
        raise HTTPException(404, "会话不存在")

    orch = get_orchestrator(sid)
    if orch:
        await orch.cancel()

    s.status = "cancelled"
    await session.commit()
    return {"ok": True}


# ═══════════════════════════════════════════
# SSE 流式端点
# ═══════════════════════════════════════════

@router.get("/sessions/{sid}/stream")
async def stream_session(sid: str, session: AsyncSession = Depends(DbSession)):
    """SSE 端点：流式推送 Agent 对话事件。

    事件类型:
      thinking       — 流式思考文本 {"text": "..."}
      thinking_start — 开始思考
      thinking_done  — 思考完成
      tool_start     — 工具调用开始 {"tool":"...", "summary":"..."}
      tool_end       — 工具调用结束 {"tool":"...", "success":bool, "result":{...}}
      card           — 交互卡片 {"card_id":"...", "card_type":"...", "data":{...}}
      message        — 非流式文本消息 {"text":"..."}
      done           — 完成 {"program":{...}}
      error          — 错误 {"error":"...", "recoverable":bool}
      cancelled      — 被取消
      status         — 状态变更 {"status":"..."}
    """
    # 会话必须存在
    s = await session.get(AgentSession, sid)
    if not s:
        raise HTTPException(404, "会话不存在")

    orch = get_orchestrator(sid)
    if not orch:
        # orchestrator 不在内存（后端重启 / 会话中途结束）：
        # 自动重建并加载历史，让旧会话能续上，而不是直接 404 中断。
        try:
            orch = ConversationOrchestrator(sid)
            await orch.start()  # start() 内会从 DB 加载历史 + 注册到 registry
        except Exception as e:
            logger.warning("重建 orchestrator 失败 sid=%s: %s", sid, e)
            raise HTTPException(
                500, f"会话无法恢复：{e}。请发送新消息触发重连。"
            )

    async def event_gen():
        # 连接建立心跳
        yield ": connected\n\n"

        try:
            while orch.is_running or not orch.events_out.empty():
                try:
                    event = await asyncio.wait_for(
                        orch.events_out.get(), timeout=15.0
                    )
                except asyncio.TimeoutError:
                    # 发送心跳保持连接
                    yield ": heartbeat\n\n"
                    continue

                event_type = event.get("type", "message")
                data = json.dumps(event, ensure_ascii=False)
                yield f"event: {event_type}\ndata: {data}\n\n"

                if event_type in ("done", "cancelled", "error"):
                    break

        except asyncio.CancelledError:
            pass
        finally:
            logger.debug("SSE 流结束: %s", sid)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


# ═══════════════════════════════════════════
# 兼容：一次性执行（提交 JOB_AGENT 任务）
# ═══════════════════════════════════════════

@router.post("/sessions/{sid}/run")
async def run_session(
    sid: str,
    body: dict | None = None,
    session: AsyncSession = Depends(DbSession),
) -> dict:
    """兼容旧版：提交一次性 JOB_AGENT 任务。"""
    s = await session.get(AgentSession, sid)
    if not s:
        raise HTTPException(404, "会话不存在")

    body = body or {}
    payload = {
        "goal": s.goal,
        "session_id": sid,
        "ratio": body.get("ratio", s.ratio),
        "mode": body.get("mode", s.mode),
    }

    s.status = "running"
    await session.commit()

    job_id = await task_manager.submit(JOB_AGENT, payload)
    return {"job_id": job_id, "session_id": sid, "ok": True}


# ═══════════════════════════════════════════
# VideoProgram CRUD
# ═══════════════════════════════════════════

@router.get("/programs")
async def list_programs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = Query(None),
    session: AsyncSession = Depends(DbSession),
):
    q = select(VideoProgram).order_by(VideoProgram.created_at.desc())
    cq = select(sa.func.count(VideoProgram.id))
    if status:
        q = q.where(VideoProgram.status == status)
        cq = cq.where(VideoProgram.status == status)
    total = (await session.execute(cq)).scalar() or 0
    q = q.limit(page_size).offset((page - 1) * page_size)
    items = (await session.execute(q)).scalars().all()
    return {
        "items": [_serialize_program(vp) for vp in items],
        "total": total, "page": page, "page_size": page_size,
    }


@router.get("/programs/{pid}")
async def get_program(
    pid: str, session: AsyncSession = Depends(DbSession),
) -> dict:
    vp = await session.get(VideoProgram, pid)
    if not vp:
        raise HTTPException(404, "节目单不存在")
    return _serialize_program(vp)


@router.delete("/programs/{pid}")
async def delete_program(
    pid: str, session: AsyncSession = Depends(DbSession),
) -> dict:
    vp = await session.get(VideoProgram, pid)
    if not vp:
        raise HTTPException(404, "节目单不存在")
    await session.delete(vp)
    await session.commit()
    return {"ok": True}
