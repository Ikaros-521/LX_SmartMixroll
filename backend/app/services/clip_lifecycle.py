"""Clip 生命周期管理：保证「同曲子 + 同尺寸 + 同模式」全局唯一。

需求背景：已合成的单曲视频对 (song_id, ratio, mode) 唯一。重新合成时
先删除旧视频（含物理文件）再合成，否则后续 AI 导演（check_clip_cache）
检测到的「已合成情况」无法保证唯一性，规划会混乱。

本模块是所有 Clip 创建/删除的统一入口，杜绝 4 处创建逻辑各自为政。
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.session import db_session
from app.models import Clip

logger = get_logger(__name__)

# prepare_clip_slot 返回的动作语义：
#   reused_ready  复用了已 ready 的片段（无需重做合成）
#   reused_busy   复用了 pending/rendering 的占位（调用方应等待现有任务）
#   created_new   无现有片段，新建了 pending 片段
#   replaced      删除了旧片段（含物理文件）后新建 pending 片段
ACTION_REUSE_READY = "reused_ready"
ACTION_REUSE_BUSY = "reused_busy"
# created_new: 本来就没有同规格记录，新建 pending
# replaced:    有同规格记录（ready 但强制重做 / error），删除旧记录（含物理文件）后新建 pending
ACTION_CREATED_NEW = "created_new"
ACTION_REPLACED = "replaced"


# ──────────────────────────────────────────────
# 文件清理
# ──────────────────────────────────────────────

def _safe_unlink(path: str | None) -> bool:
    """删除一个文件，容错（不存在/无权限不抛错）。返回是否实际删除。"""
    if not path:
        return False
    try:
        p = Path(path)
        if p.is_file():
            p.unlink()
            return True
    except Exception as e:
        logger.warning("删除文件失败 %s: %s", path, e)
    return False


def delete_clip_files(clip: Clip) -> tuple[bool, bool]:
    """删除 Clip 对应的视频文件和缩略图（容错）。不删数据库行。

    返回 (视频是否删除, 缩略图是否删除)。
    """
    v = _safe_unlink(clip.path)
    t = _safe_unlink(clip.thumbnail_path)
    if v or t:
        logger.info(
            "已清理 Clip %s 物理文件: video=%s thumb=%s",
            getattr(clip, "id", "?"), v, t,
        )
    return v, t


# ──────────────────────────────────────────────
# 唯一槽位准备
# ──────────────────────────────────────────────

async def prepare_clip_slot(
    session: AsyncSession,
    *,
    song_id: str,
    ratio: str,
    mode: str,
    template_id: str,
    wallpaper_id: str | None,
    reuse_ready: bool,
) -> tuple[Clip, str]:
    """保证 (song_id, ratio, mode) 全表唯一，返回可用的 Clip 与动作。

    | 现有同规格记录 | reuse_ready=True  | reuse_ready=False（强制重做）|
    | --- | --- | --- |
    | ready      | 复用（reused_ready）  | 删旧建新（replaced）         |
    | pending /  | 复用占位（reused_busy）| 复用占位（reused_busy）      |
    | rendering  |                       | （有任务在跑，不能删，只能等） |
    | error      | 删旧建新（replaced）  | 删旧建新（replaced）         |
    | 无         | 新建（created_new）   | 新建（created_new）          |

    本函数只 flush 到 session（不 commit），事务边界交给调用方控制。
    """
    existing = await session.execute(
        sa.select(Clip).where(
            Clip.song_id == song_id,
            Clip.ratio == ratio,
            Clip.mode == mode,
        ).limit(1)
    )
    clip = existing.scalar_one_or_none()

    if clip is not None:
        # 复用已就绪片段（调用方愿意复用）
        if clip.status == "ready" and reuse_ready:
            return clip, ACTION_REUSE_READY
        # 有任务进行中：不能删（会让在跑的 ffmpeg 产出孤儿文件），只能复用占位
        if clip.status in ("pending", "rendering"):
            return clip, ACTION_REUSE_BUSY
        # 其余（ready 但强制重做 / error）：删旧（含文件）建新
        logger.info(
            "[clip_slot] 替换 song=%s ratio=%s mode=%s 旧状态=%s",
            song_id, ratio, mode, clip.status,
        )
        delete_clip_files(clip)
        await session.delete(clip)
        await session.flush()
        return await _create_clip(
            session, song_id=song_id, ratio=ratio, mode=mode,
            template_id=template_id, wallpaper_id=wallpaper_id,
        ), ACTION_REPLACED

    # 无现有：新建
    return await _create_clip(
        session, song_id=song_id, ratio=ratio, mode=mode,
        template_id=template_id, wallpaper_id=wallpaper_id,
    ), ACTION_CREATED_NEW


async def _create_clip(
    session: AsyncSession,
    *,
    song_id: str,
    ratio: str,
    mode: str,
    template_id: str,
    wallpaper_id: str | None,
) -> Clip:
    clip = Clip(
        song_id=song_id,
        wallpaper_id=wallpaper_id,
        template_id=template_id,
        ratio=ratio,
        mode=mode,
        status="pending",
    )
    session.add(clip)
    await session.flush()
    return clip


# ──────────────────────────────────────────────
# 等待占位任务完成（reused_busy 场景）
# ──────────────────────────────────────────────

async def wait_clip_ready(
    clip_id: str, timeout: float = 300.0, poll: float = 0.5
) -> tuple[bool, str | None]:
    """轮询 Clip 状态直到 ready/error。用于复用了进行中任务的占位。

    返回 (success, error_or_none)。
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        async with db_session() as s:
            clip = await s.get(Clip, clip_id)
            if clip is None:
                return False, "片段不存在"
            if clip.status == "ready":
                return True, None
            if clip.status == "error":
                return False, (clip.error or "合成失败")
        await asyncio.sleep(poll)
    return False, "等待合成超时"


# ──────────────────────────────────────────────
# 升级期历史去重（init_db 调用）
# ──────────────────────────────────────────────

async def dedupe_clips_for_unique_index(conn: Any) -> tuple[int, int]:
    """为 (song_id, ratio, mode) 唯一索引做一次性历史去重。

    每个分组保留 1 条，删除其余（含物理文件）。
    保留优先级：ready > 其他状态；同状态下 updated_at 最新优先。
    返回 (保留条数, 删除条数)。幂等，无重复时返回 (total, 0)。
    """
    from sqlalchemy import text

    rows = await conn.execute(text(
        "SELECT id, song_id, ratio, mode, path, thumbnail_path, status "
        "FROM clips "
        "ORDER BY song_id, ratio, mode, "
        "         CASE status WHEN 'ready' THEN 0 ELSE 1 END, "
        "         updated_at DESC"
    ))
    all_rows = rows.fetchall()

    seen: set[tuple[str, str, str]] = set()
    to_delete_ids: list[str] = []
    deleted_files = 0
    for r in all_rows:
        key = (r[1], r[2], r[3])  # song_id, ratio, mode
        if key in seen:
            to_delete_ids.append(r[0])
            # 清理物理文件（视频 + 缩略图）
            if _safe_unlink(r[4]):
                deleted_files += 1
            if _safe_unlink(r[5]):
                deleted_files += 1
        else:
            seen.add(key)

    if not to_delete_ids:
        return (len(all_rows), 0)

    # 分批删除（避免 IN 列表过长）
    from sqlalchemy import bindparam
    stmt = text("DELETE FROM clips WHERE id IN :ids").bindparams(
        bindparam("ids", expanding=True)
    )
    for i in range(0, len(to_delete_ids), 500):
        batch = to_delete_ids[i:i + 500]
        await conn.execute(stmt, {"ids": batch})

    logger.info(
        "[clip_dedup] 去重完成: 保留 %d, 删除 %d 行, 清理 %d 个文件",
        len(seen), len(to_delete_ids), deleted_files,
    )
    return (len(seen), len(to_delete_ids))
