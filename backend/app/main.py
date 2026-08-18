"""FastAPI 应用入口。

启动流程（lifespan）:
  1. 初始化日志
  2. 初始化数据库表
  3. 注册任务处理器
  4. 恢复重启前中断的任务标记
  5. 关闭时清理资源
"""
from __future__ import annotations

import asyncio
import sys

# ---- Windows 事件循环策略（必须在任何事件循环创建之前设置）----
# asyncio.create_subprocess_exec 依赖 ProactorEventLoop，
# 若默认策略被 uvicorn/第三方库改成 Selector 会抛 NotImplementedError。
# 这里在最顶层先锁死正确策略。
if sys.platform == "win32":
    try:
        if not isinstance(
            asyncio.get_event_loop_policy(),
            asyncio.WindowsProactorEventLoopPolicy,  # type: ignore[attr-defined]
        ):
            asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import agent, bili_publish, clips, jobs, media, mix, pipelines, publish, settings as settings_route, songs, system, templates, wallpapers
from app.core.config import settings
from app.core.logging import get_logger, setup_logging
from app.db import close_db, init_db
from app.tasks import register_default_tasks, task_manager


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    logger = get_logger("app")
    logger.info("=== LX_SmartMixroll 启动 ===")

    await init_db()
    logger.info("数据库就绪")

    # 初始化/加载应用设置（app_settings 单行表），回写到 settings 单例
    # 使码率/无头/超时等即时以 DB 值生效（覆盖 .env 默认）
    try:
        from app.services.settings_store import ensure_settings_row
        await ensure_settings_row()
        logger.info("应用设置已加载")
    except Exception as e:
        logger.warning("加载应用设置失败，沿用 .env 默认: %s", e)

    register_default_tasks()

    # 探测视频编码器（NVENC 优先，不支持降级 CPU）
    try:
        from app.services.render.hwaccel import detect_encoder
        enc = await detect_encoder()
        logger.info(
            "视频编码器: %s (%s, %s) — %s",
            enc.video_encoder, enc.name, enc.preset, enc.reason,
        )
    except Exception as e:
        logger.warning("编码器探测失败，将使用 CPU 默认: %s", e)

    n = await task_manager.recover_interrupted()
    if n:
        logger.warning("恢复 %d 个中断任务标记", n)

    # 确保种子模板（首次启动写入）
    await _ensure_default_template()
    await _ensure_jp_template()

    logger.info("=== 启动完成，API: http://localhost:8000/docs ===")
    yield

    logger.info("=== 关闭中 ===")
    await close_db()


def _default_layout() -> dict:
    """默认双宽高比 layout（标题/字幕/进度条位置），默认与日语模板共用。"""
    return {
        "16:9": {
            "resolution": [1920, 1080],
            "title": {"x": 60, "y": 60, "fontsize": 48, "color": "white"},
            "subtitle": {
                "x": 960, "y": 900, "anchor": "center",
                "fontsize": 56, "color": "white",
                "outline_color": "black", "outline_width": 2,
            },
            "progress_bar": {"x": 0, "y": 1070, "h": 10, "color": "0x66ccff"},
        },
        "9:16": {
            "resolution": [1080, 1920],
            "title": {"x": 60, "y": 80, "fontsize": 44, "color": "white"},
            "subtitle": {
                "x": 540, "y": 1620, "anchor": "center",
                "fontsize": 52, "color": "white",
                "outline_color": "black", "outline_width": 2,
            },
            "progress_bar": {"x": 0, "y": 1900, "h": 10, "color": "0x66ccff"},
        },
    }


# 简单 ASS 模板（逐行高亮）。实际渲染由 ass_builder 构建，此处为模板留档
_ASS_TPL = (
    "[Script Info]\n"
    "ScriptType: v4.00+\n"
    "PlayResX: {{resx}}\nPlayResY: {{resy}}\n\n"
    "[V4+ Styles]\n"
    "Format: Name, Fontname, Fontsize, PrimaryColour, BackColour, "
    "Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
    "Style: Default,{{fontname}},{{fontsize}},&H00FFFFFF,&H80000000,"
    "1,0,1,{{outline}},0,{{alignment}},40,40,40\n\n"
    "[Events]\n"
    "{% for line in lines %}"
    "Dialogue: 0,{{line.start}},{{line.end}},Default,,0,0,0,,{{line.text}}\n"
    "{% endfor %}"
)


async def _ensure_default_template() -> None:
    """首次启动塞入一个默认模板。"""
    import json

    from sqlalchemy import select

    from app.db import db_session
    from app.models import Template

    async with db_session() as session:
        exists = (
            await session.execute(select(Template).where(Template.is_default == True))  # noqa: E712
        ).scalar_one_or_none()
        if exists:
            return

        t = Template(
            name="默认模板",
            description="逐行高亮字幕 + 标题 + 进度条，支持 16:9 与 9:16",
            ratios=json.dumps(["16:9", "9:16"]),
            layout_json=json.dumps(_default_layout(), ensure_ascii=False),
            ass_template=_ASS_TPL,
            transitions_json=json.dumps({"type": "fade", "duration": 0.5}),
            is_default=True,
        )
        session.add(t)
        await session.commit()
        get_logger("app").info("已创建默认模板")


async def _ensure_jp_template() -> None:
    """首次启动塞入日语模板（Noto Serif JP，锁定日语字体）。"""
    import json

    from sqlalchemy import select

    from app.core.config import settings
    from app.db import db_session
    from app.models import Template

    async with db_session() as session:
        exists = (
            await session.execute(select(Template).where(Template.name == "日语模板"))
        ).scalar_one_or_none()
        if exists:
            return

        # layout 顶层 font 键锁定字体：渲染时字幕/标题均用日语字体，
        # 完整覆盖平/片假名与日文汉字（视觉样式与默认模板一致）。
        layout = {
            "font": {
                "family": settings.JP_FONT_FAMILY,
                "file": settings.JP_FONT_FILE,
            },
            **_default_layout(),
        }

        t = Template(
            name="日语模板",
            description=(
                "日语歌曲模板：Noto Serif JP 字体，完整假名/汉字支持，"
                "16:9 与 9:16（样式与默认模板一致）"
            ),
            ratios=json.dumps(["16:9", "9:16"]),
            layout_json=json.dumps(layout, ensure_ascii=False),
            ass_template=_ASS_TPL,
            transitions_json=json.dumps({"type": "fade", "duration": 0.5}),
            is_default=False,
        )
        session.add(t)
        await session.commit()
        get_logger("app").info("已创建日语模板")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version="0.1.0",
        description="音乐视频混排系统 API",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    prefix = settings.API_V1_PREFIX
    app.include_router(songs.router, prefix=prefix)
    app.include_router(wallpapers.router, prefix=prefix)
    app.include_router(templates.router, prefix=prefix)
    app.include_router(clips.router, prefix=prefix)
    app.include_router(mix.router, prefix=prefix)
    app.include_router(publish.router, prefix=prefix)
    app.include_router(bili_publish.router, prefix=prefix)
    app.include_router(pipelines.router, prefix=prefix)
    app.include_router(agent.router, prefix=prefix)
    app.include_router(jobs.router, prefix=prefix)
    app.include_router(media.router, prefix=prefix)
    app.include_router(system.router, prefix=prefix)
    app.include_router(settings_route.router, prefix=prefix)

    @app.get("/health", tags=["meta"])
    async def health() -> dict:
        return {"status": "ok", "app": settings.APP_NAME}

    @app.get("/", tags=["meta"])
    async def root() -> dict:
        return {
            "app": settings.APP_NAME,
            "version": "0.1.0",
            "docs": "/docs",
            "api": settings.API_V1_PREFIX,
        }

    return app


app = create_app()
