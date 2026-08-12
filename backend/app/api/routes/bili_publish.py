"""一键视频发布 API 路由（浏览器自动化）。

挂在 /api/v1/publish 下，负责：
- /status：功能就绪状态（浏览器引擎 + 各平台元信息）
- /accounts：账号管理（列出/登录/校验/删除）
- /tasks：发布任务（创建/列出/详情/取消）

与 routes/publish.py（/mix 前缀的发布素材生成）区分：
- routes/publish.py 生成发布「素材」（标题/简介/封面）
- 本路由执行实际的「发布动作」（上传到 B站等平台）
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession
from app.core.config import settings
from app.models import MixProject, PublishAccount, PublishTask
from app.models.job import JOB_PUBLISH
from app.services.publish.browser import _browser
from app.services.publish.browser._cookie import has_account, list_accounts, remove_account
from app.services.publish.browser.types import (
    IMPLEMENTED_PLATFORMS,
    PLATFORM_META,
    PLATFORMS,
    is_implemented_platform,
)
from app.services.publish.runner import (
    cancel as runner_cancel,
    is_running as runner_is_running,
    preflight,
    start_login_worker,
)
from app.tasks import task_manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/publish", tags=["publish-action"])


# ── 请求 schema ────────────────────────────────────────────────────────────
class LoginRequest(BaseModel):
    account: Optional[str] = Field("main", description="账号标识，默认 main")


class CheckLoginRequest(BaseModel):
    account: Optional[str] = Field("main")


class UpdateAccountRequest(BaseModel):
    display_name: Optional[str] = None


class PublishItemRequest(BaseModel):
    """单个平台的发布请求项。"""
    platform: str = "bilibili"
    account: str = "main"
    title: Optional[str] = None        # 不传则用 MixProject 已生成的
    description: Optional[str] = None
    tags: Optional[list[str]] = None
    cover_path: Optional[str] = None
    publish_strategy: str = "immediate"
    publish_date: Optional[str] = None


class CreatePublishTaskRequest(BaseModel):
    """创建发布任务。从混排项目取视频和发布素材。"""
    project_id: str
    items: list[PublishItemRequest] = Field(
        default_factory=lambda: [PublishItemRequest()],
        description="目标平台列表，默认 [bilibili/main]",
    )
    headless: bool = Field(
        default=None,
        description="是否无头；不传则用 settings.PUBLISH_HEADLESS",
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── 状态 ──────────────────────────────────────────────────────────────────
@router.get("/status")
async def get_status():
    """功能就绪状态：浏览器引擎命中情况 + 各平台元信息。"""
    browser_status = _browser.status_dict()
    platforms_info = []
    for p in PLATFORMS:
        meta = PLATFORM_META[p]
        has_logged = has_account(p)
        platforms_info.append({
            "platform": p,
            "label": meta["label"],
            "implemented": meta["implemented"],
            "risk": meta["risk"],
            "has_account": has_logged,
        })
    return {
        "ready": browser_status["ready"],
        "browser": browser_status,
        "platforms": platforms_info,
        "implemented_platforms": IMPLEMENTED_PLATFORMS,
    }


# ── 账号 ──────────────────────────────────────────────────────────────────
@router.get("/accounts")
async def get_accounts(
    platform: str | None = None,
    session: AsyncSession = Depends(DbSession),
):
    """列出账号（可按平台过滤）。

    合并 DB 记录与 cookie 文件实际存在性：以 cookie 文件为准（真实登录态），
    DB 记录补充 last_login_at 等元信息。
    """
    target_platforms = [platform] if platform else PLATFORMS

    # 读 DB 记录
    db_q = sa.select(PublishAccount)
    if platform:
        db_q = db_q.where(PublishAccount.platform == platform)
    db_rows = (await session.execute(db_q)).scalars().all()
    db_accounts = {f"{a.platform}:{a.account}": a for a in db_rows}

    result = []
    for p in target_platforms:
        for acc in list_accounts(p):
            key = f"{p}:{acc['account']}"
            db_info = db_accounts.get(key)
            result.append({
                "platform": p,
                "account": acc["account"],
                "login_status": db_info.login_status if db_info else "logged_in",
                "display_name": db_info.display_name if db_info else None,
                "last_login_at": db_info.last_login_at.isoformat() if db_info and db_info.last_login_at else None,
                "last_used_at": db_info.last_used_at.isoformat() if db_info and db_info.last_used_at else None,
                "last_error": db_info.last_error if db_info else None,
            })
    return {"accounts": result}


@router.post("/accounts/{platform}/login")
async def login_account(
    platform: str,
    body: LoginRequest,
    session: AsyncSession = Depends(DbSession),
):
    """触发扫码登录（拉起可见浏览器子进程）。"""
    if not is_implemented_platform(platform):
        raise HTTPException(status_code=400, detail=f"平台 {platform} 暂未实现登录功能")
    if not _browser.is_ready():
        raise HTTPException(
            status_code=400,
            detail="浏览器引擎未就绪：未检测到本地 Chrome/Edge，且包内 Chromium 不可用。"
                   "请先安装：patchright install chromium",
        )

    # 前置环境自检：确认 patchright 可导入 + 浏览器内核真能启动。
    # 避免子进程静默崩溃（如缺依赖），让用户傻等浏览器弹出却什么都没发生。
    try:
        await preflight()
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))

    account = body.account or "main"

    async def _on_complete(p, acc, success, log_tail):
        # 用独立 session 写回（回调在子进程结束后触发，原请求 session 已关闭）
        from app.db.session import db_session
        from app.models import PublishAccount as PA
        label = PLATFORM_META.get(p, {}).get("label", p)
        async with db_session() as s:
            existing = (
                await s.execute(
                    sa.select(PA).where(PA.platform == p, PA.account == acc)
                )
            ).scalar_one_or_none()
            now = datetime.utcnow()
            if success:
                # 成功：清错误、更新登录时间；display_name 仅在为空时兜底命名
                display_name = (existing.display_name if existing and existing.display_name else f"{label}-{acc}")
                if existing:
                    existing.login_status = "logged_in"
                    existing.last_error = None
                    existing.last_login_at = now
                    if not existing.display_name:
                        existing.display_name = display_name
                else:
                    s.add(PA(
                        platform=p, account=acc, display_name=display_name,
                        login_status="logged_in", last_login_at=now,
                    ))
            else:
                if existing:
                    existing.login_status = "expired"
                    existing.last_error = (log_tail or "登录失败")[:1000]
                else:
                    s.add(PA(
                        platform=p, account=acc, login_status="expired",
                        last_error=(log_tail or "登录失败")[:1000],
                    ))
            await s.commit()

    # 登录子进程是独立进程，需显式传入超时（主进程 settings 单例无法跨进程共享）
    # settings 已由 settings_store 在启动/更新时回写，直接读即可
    login_timeouts = {
        "goto": settings.PUBLISH_TIMEOUT_GOTO,
        "login_scan": settings.PUBLISH_TIMEOUT_LOGIN_SCAN,
        "selector": settings.PUBLISH_TIMEOUT_SELECTOR,
    }
    asyncio.create_task(start_login_worker(platform, account, on_complete=_on_complete,
                                           timeouts=login_timeouts))

    return {"message": f"已启动 {platform} 登录流程，请在弹出的浏览器中扫码", "account": account}


@router.post("/accounts/{platform}/check")
async def check_account(
    platform: str,
    body: CheckLoginRequest,
    session: AsyncSession = Depends(DbSession),
):
    """校验某账号登录态是否仍有效（精确判定，会打开浏览器）。"""
    if not is_implemented_platform(platform):
        raise HTTPException(status_code=400, detail=f"平台 {platform} 暂未实现")
    account = body.account or "main"
    if not has_account(platform, account):
        return {"platform": platform, "account": account, "valid": False, "message": "未找到该账号 cookie"}

    try:
        from app.services.publish.browser import generic
        valid = await generic.check_login(platform, account)
    except Exception as exc:
        logger.exception("校验登录态异常")
        return {"platform": platform, "account": account, "valid": False, "message": f"校验异常: {exc}"}

    # 更新 DB 登录态
    acc_row = (
        await session.execute(
            sa.select(PublishAccount).where(
                PublishAccount.platform == platform, PublishAccount.account == account,
            )
        )
    ).scalar_one_or_none()
    if acc_row:
        acc_row.login_status = "logged_in" if valid else "expired"
        await session.commit()
    return {"platform": platform, "account": account, "valid": valid}


@router.delete("/accounts/{platform}/{account}")
async def delete_account(
    platform: str,
    account: str,
    session: AsyncSession = Depends(DbSession),
):
    """删除账号（清 cookie + DB 记录）。"""
    removed = remove_account(platform, account)
    await session.execute(
        sa.delete(PublishAccount).where(
            PublishAccount.platform == platform, PublishAccount.account == account,
        )
    )
    await session.commit()
    return {"removed": removed, "platform": platform, "account": account}


@router.patch("/accounts/{platform}/{account}")
async def update_account(
    platform: str,
    account: str,
    body: UpdateAccountRequest,
    session: AsyncSession = Depends(DbSession),
):
    """更新账号信息（用户编辑自定义显示名称）。"""
    name = body.display_name.strip() if body.display_name else None
    result = await session.execute(
        sa.update(PublishAccount)
        .where(PublishAccount.platform == platform, PublishAccount.account == account)
        .values(display_name=name)
    )
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail=f"未找到账号 {platform}/{account}")
    await session.commit()
    return {"platform": platform, "account": account, "display_name": name, "updated": True}


# ── 任务 ──────────────────────────────────────────────────────────────────
@router.post("/tasks")
async def create_task(
    body: CreatePublishTaskRequest,
    session: AsyncSession = Depends(DbSession),
):
    """创建发布任务：校验项目+账号 → 提交 JOB_PUBLISH 异步任务。

    实际发布素材（标题/简介/标签/封面）从 MixProject 已生成内容读取，
    若 body.items 里指定了则覆盖。
    """
    # 前置环境自检：缺依赖/浏览器不可用时立即 400，避免任务提交后才崩
    if not _browser.is_ready():
        raise HTTPException(
            status_code=400,
            detail="浏览器引擎未就绪，请先安装：patchright install chromium",
        )
    try:
        await preflight()
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # 校验项目存在且有视频
    proj = await session.get(MixProject, body.project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="项目不存在")
    if not proj.output_path:
        raise HTTPException(status_code=400, detail="项目还没有合成视频，无法发布")
    video_path = proj.output_path
    p = Path(video_path)
    if not p.is_absolute():
        p = (settings.media_dir / p).resolve()
    if not p.is_file():
        raise HTTPException(status_code=400, detail=f"视频文件不存在: {video_path}")

    # 校验平台 + 账号登录态
    for it in body.items:
        if not is_implemented_platform(it.platform):
            raise HTTPException(status_code=400, detail=f"平台 {it.platform} 暂未实现")
        if not has_account(it.platform, it.account):
            raise HTTPException(
                status_code=400,
                detail=f"平台 {it.platform} 账号 {it.account} 未登录，请先登录",
            )

    # 交给 JOB_PUBLISH 任务处理（任务内部从 MixProject 读完整发布素材）
    headless = body.headless if body.headless is not None else settings.PUBLISH_HEADLESS
    job_id = await task_manager.submit(
        JOB_PUBLISH,
        {
            "project_id": body.project_id,
            # 目前任务函数按「单平台」实现（取 items[0]）；保留 items 结构以便未来多平台
            "platform": body.items[0].platform,
            "account": body.items[0].account,
            "headless": headless,
            "title": body.items[0].title,
            "description": body.items[0].description,
            "tags": body.items[0].tags,
            "cover_path": body.items[0].cover_path,
        },
    )
    return {"job_id": job_id, "project_id": body.project_id, "status": "pending", "ok": True}


@router.get("/tasks")
async def list_tasks(
    limit: int = 50,
    offset: int = 0,
    session: AsyncSession = Depends(DbSession),
):
    """列发布任务（分页）。"""
    q = (
        sa.select(PublishTask)
        .order_by(PublishTask.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = (await session.execute(q)).scalars().all()
    items = [_serialize_task(t) for t in rows]
    return {"tasks": items, "total": len(items)}


@router.get("/tasks/{task_id}")
async def get_task(task_id: str, session: AsyncSession = Depends(DbSession)):
    """任务详情（前端轮询用）。"""
    t = await session.get(PublishTask, task_id)
    if not t:
        raise HTTPException(status_code=404, detail="发布任务不存在")
    out = _serialize_task(t)
    out["running"] = runner_is_running(task_id)
    return out


@router.delete("/tasks/{task_id}")
async def cancel_task(task_id: str, session: AsyncSession = Depends(DbSession)):
    """取消发布任务。"""
    t = await session.get(PublishTask, task_id)
    if not t:
        raise HTTPException(status_code=404, detail="发布任务不存在")
    if not runner_is_running(task_id):
        if t.status in ("running", "pending"):
            t.status = "cancelled"
            await session.commit()
        return {"cancelled": True, "message": "任务已结束，状态置为已取消"}
    ok = runner_cancel(task_id)
    return {"cancelled": ok}


def _serialize_task(t: PublishTask) -> dict:
    """序列化 PublishTask，解析 JSON 字段。"""
    out = {
        "id": t.id,
        "video_path": t.video_path,
        "video_name": t.video_name,
        "mix_project_id": t.mix_project_id,
        "status": t.status,
        "progress_pct": t.progress_pct,
        "log": t.log,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }
    for k in ("items_json", "progress_json", "result_json"):
        raw = getattr(t, k, None)
        if raw:
            try:
                out[k] = json.loads(raw)
            except Exception:
                out[k] = raw
    return out
