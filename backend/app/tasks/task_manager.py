"""轻量任务管理器（替代 Celery/Redis）。

设计要点：
- 用 asyncio 协程跑业务逻辑；ffmpeg 走 asyncio.create_subprocess_exec
- 每个任务对应一个 Job 行（持久化状态）
- 并发上限按任务类型分桶：render 类受 MAX_RENDER_CONCURRENCY 限制，
  crawl 类受 MAX_CRAWL_CONCURRENCY 限制，超出则排队
- 状态变更通过 SSE 广播给前端
- 重启后扫描 status=running → 标 interrupted
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import traceback
from collections import defaultdict
from typing import Any, Awaitable, Callable

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.db.session import db_session
from app.models.job import (
    STATUS_CANCELED,
    STATUS_FAILED,
    STATUS_INTERRUPTED,
    STATUS_PENDING,
    STATUS_RUNNING,
    STATUS_SUCCESS,
    Job,
)

logger = get_logger(__name__)

# 任务执行函数签名：(job_id, payload) -> result_dict
TaskFunc = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


class TaskManager:
    """进程内任务调度器。单例。"""

    def __init__(self) -> None:
        # 注册的任务处理函数: type -> func
        self._handlers: dict[str, TaskFunc] = {}
        # 正在跑的 asyncio.Task: job_id -> asyncio.Task
        self._running: dict[str, asyncio.Task] = {}
        # 排队信号量（按任务类型分桶）
        self._semaphores: dict[str, asyncio.Semaphore] = {}
        # SSE 订阅者: 每个 subscriber 是一个 asyncio.Queue
        self._subscribers: set[asyncio.Queue] = set()
        self._lock = asyncio.Lock()

    # ---------- 注册 ----------
    def register(self, job_type: str, func: TaskFunc) -> None:
        self._handlers[job_type] = func
        logger.debug("注册任务处理器: %s", job_type)

    def _get_semaphore(self, job_type: str) -> asyncio.Semaphore:
        if job_type not in self._semaphores:
            if "render" in job_type:
                limit = settings.MAX_RENDER_CONCURRENCY
            elif "crawl" in job_type:
                limit = settings.MAX_CRAWL_CONCURRENCY
            elif "publish" in job_type:
                # 发布任务会拉起可见/无头浏览器子进程，并发开多个窗口
                # 既吃资源也容易触发风控，限制为 1（排队串行）
                limit = 1
            else:
                limit = 2
            self._semaphores[job_type] = asyncio.Semaphore(limit)
        return self._semaphores[job_type]

    # ---------- 提交任务 ----------
    async def submit(
        self,
        job_type: str,
        payload: dict[str, Any] | None = None,
        job_id: str | None = None,
    ) -> str:
        """提交一个任务，返回 job_id。

        job_id 可由调用方预先指定（如先把 Job 入库再提交）。
        """
        if job_type not in self._handlers:
            raise ValueError(f"未注册的任务类型: {job_type}")

        payload = payload or {}

        # 若未提供 job_id，先入库 Job
        if job_id is None:
            async with db_session() as session:
                job = Job(
                    type=job_type,
                    status=STATUS_PENDING,
                    payload_json=json.dumps(payload, ensure_ascii=False),
                )
                session.add(job)
                await session.commit()
                job_id = job.id

        # 创建 asyncio.Task
        task = asyncio.create_task(self._run(job_id, job_type, payload))
        async with self._lock:
            self._running[job_id] = task
        logger.info("任务已提交: %s [%s]", job_id, job_type)
        return job_id

    async def _run(self, job_id: str, job_type: str, payload: dict[str, Any]) -> None:
        """实际执行逻辑。"""
        sem = self._get_semaphore(job_type)
        func = self._handlers[job_type]

        await self._set_status(job_id, STATUS_RUNNING, message="排队中", started=True)

        try:
            async with sem:
                await self._set_status(
                    job_id, STATUS_RUNNING, message="开始执行", progress=0.0
                )
                result = await func(job_id, payload)

            await self._set_status(
                job_id,
                STATUS_SUCCESS,
                progress=1.0,
                message="完成",
                result=result,
                finished=True,
            )
            logger.info("任务完成: %s", job_id)

        except asyncio.CancelledError:
            await self._set_status(
                job_id, STATUS_CANCELED, message="已取消", finished=True
            )
            raise
        except Exception as e:
            err = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
            await self._set_status(
                job_id, STATUS_FAILED, error=err, message="失败", finished=True
            )
            logger.exception("任务失败: %s", job_id)
        finally:
            async with self._lock:
                self._running.pop(job_id, None)

    # ---------- 状态更新（任务内部调用）----------
    async def update_progress(
        self, job_id: str, progress: float, message: str | None = None
    ) -> None:
        await self._set_status(
            job_id, STATUS_RUNNING, progress=progress, message=message
        )

    async def _set_status(
        self,
        job_id: str,
        status: str,
        *,
        progress: float | None = None,
        message: str | None = None,
        error: str | None = None,
        result: dict | None = None,
        started: bool = False,
        finished: bool = False,
    ) -> None:
        """更新 Job 行并广播 SSE。"""
        update_vals: dict[str, Any] = {"status": status}
        if progress is not None:
            update_vals["progress"] = max(0.0, min(1.0, progress))
        if message is not None:
            update_vals["message"] = message[:500]
        if error is not None:
            update_vals["error"] = error
        if result is not None:
            update_vals["result_json"] = json.dumps(result, ensure_ascii=False)
        if started:
            update_vals["started_at"] = dt.datetime.utcnow()
        if finished:
            update_vals["finished_at"] = dt.datetime.utcnow()

        async with db_session() as session:
            # 读 type（广播事件需要，前端按 type 路由自动刷新与结果展示）
            job = await session.get(Job, job_id)
            job_type = job.type if job else ""
            await session.execute(
                sa.update(Job).where(Job.id == job_id).values(**update_vals)
            )
            await session.commit()

        # 广播（完成态带 result，让前端实时感知跳过/失败计数等）
        event: dict[str, Any] = {
            "job_id": job_id,
            "type": job_type,
            "status": status,
            "progress": update_vals.get("progress"),
            "message": message,
        }
        if result is not None:
            event["result"] = result
        await self._broadcast(event)

    # ---------- 取消 ----------
    async def cancel(self, job_id: str) -> bool:
        async with self._lock:
            task = self._running.get(job_id)
        if task and not task.done():
            task.cancel()
            return True
        return False

    def is_running(self, job_id: str) -> bool:
        task = self._running.get(job_id)
        return task is not None and not task.done()

    # ---------- SSE 订阅 ----------
    async def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers.discard(q)

    async def _broadcast(self, event: dict[str, Any]) -> None:
        """向所有 SSE 订阅者推送事件。队列满则丢弃。"""
        dead: list[asyncio.Queue] = []
        for q in self._subscribers:
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                dead.append(q)
        for q in dead:
            self._subscribers.discard(q)

    # ---------- 启动时恢复 ----------
    async def recover_interrupted(self) -> int:
        """把重启前 status=running 的任务标为 interrupted。"""
        async with db_session() as session:
            result = await session.execute(
                sa.update(Job)
                .where(Job.status == STATUS_RUNNING)
                .values(status=STATUS_INTERRUPTED, message="进程重启，任务中断")
            )
            await session.commit()
            return result.rowcount or 0


# 全局单例
task_manager = TaskManager()


def register_default_tasks() -> None:
    """注册各业务任务处理器。在应用启动时调用。"""
    from app.tasks import agent_tasks, crawl_tasks, mix_tasks, pipeline_tasks, publish_tasks, render_tasks  # noqa: F401
    # 导入 providers 触发各 provider 的自动注册（netease 等）
    import app.services.providers  # noqa: F401

    crawl_tasks.register()
    render_tasks.register()
    mix_tasks.register()
    pipeline_tasks.register()
    agent_tasks.register()
    publish_tasks.register()
    logger.info("默认任务处理器已注册")
