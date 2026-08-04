"""Agent 编排任务。

Agent 不再是一次性执行，改为后台 ConversationOrchestrator 模式：
- 路由层直接调用 orchestrator.start() 启动后台任务
- 此文件保留 JOB_AGENT 注册以兼容旧的同步模式
- 实际编排逻辑在 services/agent/orchestrator.py
"""
from __future__ import annotations

import json
from typing import Any

from app.core.logging import get_logger
from app.db.session import db_session
from app.models import AgentSession, AgentMessage
from app.models.job import JOB_AGENT
from app.services.agent.orchestrator import ConversationOrchestrator
from app.tasks.task_manager import task_manager

logger = get_logger(__name__)


async def run_agent(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """兼容性：直接执行 Agent 编排（非会话模式）。

    也用于首次创建会话后的自动执行。
    """
    goal = payload.get("goal", "")
    session_id = payload.get("session_id")

    if not goal:
        raise ValueError("缺少 goal")

    logger.info("[agent %s] 开始: %s", job_id, goal[:100])

    # 确保 AgentSession 存在
    async with db_session() as s:
        if session_id:
            session = await s.get(AgentSession, session_id)
        else:
            session = None

        if not session:
            session = AgentSession(
                title=goal[:50],
                goal=goal,
                ratio=payload.get("ratio", "16:9"),
                mode=payload.get("mode", "full"),
                status="running",
            )
            s.add(session)
            await s.commit()
            await s.refresh(session)
            session_id = session.id

        session.status = "running"
        await s.commit()

    # 创建 orchestrator 并发送初始消息
    orchestrator = ConversationOrchestrator(session_id)

    async def on_progress(progress: float, message: str) -> None:
        await task_manager.update_progress(job_id, progress, message)

    async def forward_events():
        """把 orchestrator 事件转发为 task progress。"""
        while orchestrator.is_running:
            try:
                event = await asyncio.wait_for(orchestrator.events_out.get(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            if event["type"] == "tool_start":
                await on_progress(0.5, f"执行: {event.get('summary', '')}")
            elif event["type"] == "done":
                await on_progress(1.0, "完成")
                break
            elif event["type"] == "error":
                await on_progress(1.0, f"错误: {event.get('error', '')[:50]}")
                break

    import asyncio
    await orchestrator.start()
    await orchestrator.send_message(goal)

    # 等待完成或超时
    try:
        await asyncio.wait_for(forward_events(), timeout=600)
    except asyncio.TimeoutError:
        await orchestrator.cancel()

    # 保存结果
    async with db_session() as s:
        session = await s.get(AgentSession, session_id)
        if session:
            session.status = "done" if not orchestrator._cancelled else "cancelled"
            await s.commit()

    return {"session_id": session_id, "ok": True}


def register() -> None:
    task_manager.register(JOB_AGENT, run_agent)
