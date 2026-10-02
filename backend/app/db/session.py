"""异步数据库会话。

使用 aiosqlite 异步驱动。FastAPI 依赖注入用 get_db_session()。
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings
from app.core.logging import get_logger
from app.db.base import Base

logger = get_logger(__name__)

# 延迟创建 engine，便于测试覆盖
_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            settings.db_url,
            echo=False,
            future=True,
            # SQLite 需要额外参数允许跨线程/检查 same_thread
            connect_args={"check_same_thread": False},
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def init_db() -> None:
    """应用启动时调用：创建表（开发期；生产用 Alembic）。"""
    engine = get_engine()
    # 导入所有模型让 Base.metadata 感知
    import app.models  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # 补全新增列（SQLite 无 ALTER TABLE ADD COLUMN 的 alembic 流程时的兜底）
        await _ensure_columns(conn)
        # 补全 (song_id, ratio, mode) 唯一约束（含历史去重）
        await _ensure_clips_unique(conn)
    logger.info("数据库表已就绪: %s", settings.db_url)


async def _ensure_clips_unique(conn) -> None:
    """保证 clips(song_id, ratio, mode) 唯一。

    create_all 不会给已存在的表追加 UniqueConstraint，这里手动建唯一索引。
    若存在历史重复数据，先去重清理（每个规格保留最新 ready 一条，删其余含文件），
    再创建索引。幂等。
    """
    from sqlalchemy import text

    idx_name = "ix_clips_song_ratio_mode"
    # 已存在则跳过
    rows = await conn.execute(text(
        "SELECT name FROM sqlite_master WHERE type='index' AND name=:n"
    ), {"n": idx_name})
    if rows.fetchone() is not None:
        return

    # 先去重（仅在存在重复时删数据 + 文件）
    from app.services.clip_lifecycle import dedupe_clips_for_unique_index
    try:
        kept, removed = await dedupe_clips_for_unique_index(conn)
        if removed > 0:
            logger.info("[db_upgrade] clips 历史去重: 保留 %d, 删除 %d", kept, removed)
    except Exception as e:
        logger.warning("[db_upgrade] clips 去重失败: %s", e)

    # 创建唯一索引
    try:
        await conn.execute(text(
            f"CREATE UNIQUE INDEX IF NOT EXISTS {idx_name} "
            f"ON clips(song_id, ratio, mode)"
        ))
        logger.info("[db_upgrade] 已创建 clips 唯一索引: %s", idx_name)
    except Exception as e:
        logger.error(
            "[db_upgrade] 创建 clips 唯一索引失败（可能仍有重复数据）: %s", e
        )


async def _ensure_columns(conn) -> None:
    """对已存在的表补全新增列（幂等）。

    SQLite 的 ADD COLUMN 不支持 IF NOT EXISTS，这里先查 PRAGMA table_info
    再决定是否 ALTER。新增模型列时在此登记即可，无需引入完整 alembic 迁移。
    """
    from sqlalchemy import text

    # (表名, 列名, DDL 类型) —— 新增列在此追加
    additions = [
        ("agent_messages", "reasoning_content", "TEXT"),
        # MixProject 发布信息字段
        ("mix_projects", "publish_title", "VARCHAR(256)"),
        ("mix_projects", "publish_description", "TEXT"),
        ("mix_projects", "publish_tags_json", "TEXT"),
        ("mix_projects", "cover_landscape_path", "VARCHAR(512)"),
        ("mix_projects", "cover_portrait_path", "VARCHAR(512)"),
        ("mix_projects", "cover_ratio_4_3_path", "VARCHAR(512)"),
        ("mix_projects", "cover_label_mode", "VARCHAR(16) DEFAULT 'title_artist'"),
    ]
    for table, column, ddl in additions:
        # 查现有列
        rows = await conn.execute(text(f"PRAGMA table_info({table})"))
        existing = {r[1] for r in rows.fetchall()}
        if column not in existing:
            try:
                await conn.execute(
                    text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
                )
                logger.info("已补全列: %s.%s", table, column)
            except Exception as e:  # 表不存在等，忽略
                logger.debug("补全列 %s.%s 跳过: %s", table, column, e)


async def close_db() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 依赖：提供数据库会话。"""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """非依赖场景（如后台任务）使用的上下文管理器。"""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
