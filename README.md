# LX_SmartMixroll · 音乐视频混排系统

按主题/风格/歌手/热度混排音乐，编排后合成一个长视频，用于视频分发。

完整工作流：**爬取音乐+歌词 → 爬取动态壁纸 → 单首视频合成（固定模板）→ 按规则混排 → 拼接长视频**。

> ⚠️ **合规提醒**：本工具仅供个人学习与本地使用。音乐/壁纸版权归原权利人所有，
> 公开分发生成的视频前请务必取得相应版权授权。详见 [docs/compliance.md](docs/compliance.md)。

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | Python 3.10 · FastAPI · SQLAlchemy 2 (async) · aiosqlite · Alembic |
| 视频引擎 | FFmpeg + libass（字幕烧录）· pydub · librosa |
| 任务编排 | 自研轻量 TaskManager（asyncio，无 Redis/Celery） |
| 爬虫 | httpx · yt-dlp · NeteaseCloudMusicApi · Pexels/Pixabay API |
| 前端 | React 18 · Vite · TypeScript · Ant Design 5 · Zustand · react-query · dnd-kit |
| 包管理 | npm（前端）/ pip+venv（后端） |

## 架构

详见 [docs/architecture.md](docs/architecture.md)。一句话：单机单进程，
FastAPI + 进程内 asyncio TaskManager + ffmpeg 子进程 + SSE 实时进度。

```
前端 React ──HTTP/SSE──▶ FastAPI
                            ├─ REST API
                            ├─ SSE 进度推送
                            └─ TaskManager (asyncio)
                               ├─ 爬取 (httpx/yt-dlp)
                               ├─ 单首合成 (ffmpeg)
                               └─ 混排拼接 (ffmpeg concat)
                            ─── SQLite + 文件系统 ───
```

## 环境要求

- **Python 3.10+**
- **Node.js 18+**（推荐 24）
- **npm**（随 Node 安装）
- **FFmpeg**（需带 libass 支持；推荐 full build）

## 快速开始

### 1. 检查环境

```bash
python scripts/check_env.py
```

脚本会检查 Python/Node/ffmpeg/venv/依赖是否就绪，并按需给出修复建议。

### 2. 后端初始化（首次）

```bash
python scripts/setup_backend.py
```

自动创建 `backend/.venv` 并安装依赖。

### 3. 配置 FFmpeg 路径

编辑 `backend/.env`（从 `.env.example` 复制），把 `FFMPEG_BIN` / `FFPROBE_BIN`
指向你的 ffmpeg 可执行文件，例如：

```
FFMPEG_BIN=D:/ffmpeg-full_build/bin/ffmpeg.exe
FFPROBE_BIN=D:/ffmpeg-full_build/bin/ffprobe.exe
```

（若 ffmpeg 已在系统 PATH，保持默认 `ffmpeg` 即可。）

### 4. 前端初始化（首次）

```bash
cd frontend
npm install
```

> 注：本项目默认使用 npm。pnpm 因其 build script 限制会导致 esbuild 安装异常，
> 若坚持用 pnpm 需先执行交互式 `pnpm approve-builds` 批准 esbuild。

### 5. 启动开发环境

```bash
python scripts/dev.py
```

同时拉起后端（http://127.0.0.1:8000）和前端（http://localhost:5173）。

或分别启动：
```bash
# 后端
cd backend && .venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
# 前端
cd frontend && npm run dev
```

启动后：
- 前端管理界面：http://localhost:5173
- 后端 API 文档（Swagger）：http://127.0.0.1:8000/docs

## 项目结构

```
LX_SmartMixroll/
├── backend/
│   ├── app/
│   │   ├── api/routes/     # songs/wallpapers/templates/clips/mix/jobs
│   │   ├── core/           # config, logging
│   │   ├── db/             # SQLAlchemy 异步会话
│   │   ├── models/         # Song/Wallpaper/Template/Clip/MixProject/MixItem/Job
│   │   ├── schemas/        # Pydantic
│   │   ├── services/
│   │   │   ├── providers/  # 音乐源 (netease/local/ytdlp) 可插拔
│   │   │   ├── wallpaper/  # 壁纸源 (pexels/pixabay)
│   │   │   ├── render/     # ffmpeg + ass + template
│   │   │   ├── mix/        # 混排引擎
│   │   │   └── analyze/    # 高潮检测
│   │   ├── tasks/          # TaskManager + ffmpeg + 业务任务
│   │   └── main.py
│   ├── data/               # 媒体存储 (audio/lrc/wallpapers/clips/outputs)
│   ├── templates/          # ASS Jinja2 模板
│   ├── alembic/            # 数据库迁移
│   └── requirements.txt
├── frontend/
│   └── src/{pages,components,stores,api,types,hooks,layouts}
├── scripts/                # dev.py / check_env.py / setup_backend.py
└── docs/                   # architecture.md / compliance.md
```

## 功能页面

| 页面 | 功能 |
|---|---|
| 概览 | 各资源数量统计 |
| 曲库 | 搜索/爬取音乐、本地导入、编辑分类、删除 |
| 壁纸库 | 爬取动态壁纸、按主题筛选 |
| 模板 | 字幕/标题/进度条样式管理 |
| 片段 | 单首视频合成（选歌曲+壁纸+模板+宽高比+模式） |
| 混排 | 按规则编排片段、生成长视频 |
| 任务 | 所有异步任务实时进度（SSE 推送） |

## 开发路线图

- ✅ **阶段 0** — 脚手架（当前）
  - 后端 API + TaskManager + SSE 骨架
  - 前端管理界面骨架（7 页面）
  - 默认模板种子、环境检测、一键启动
- ⬜ **阶段 1** — 核心管线跑通
  - 网易云 provider 接入（含歌词）
  - 单首合成端到端（音频+壁纸+逐行字幕 → MP4）
- ⬜ **阶段 2** — 混排引擎
  - 筛选+排序规则引擎
  - concat 拼接 + xfade 转场
- ⬜ **阶段 3** — 完整前端
  - 混排拖拽编排、任务监控完善、预览/下载
- ⬜ **阶段 4** — 增强
  - 双宽高比一键切换、高潮截取、逐字 KTV 字幕、更多 provider

## 许可与版权

代码采用 MIT 协议。但**音乐/壁纸素材的版权归属原权利人**，
使用者需自行确保使用方式合法合规。详见 [docs/compliance.md](docs/compliance.md)。
