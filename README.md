# LX_SmartMixroll · 音乐视频混排系统

按主题/风格/歌手/热度混排音乐，编排后合成一个长视频，用于视频分发。

完整工作流：**爬取音乐+歌词 → 搜索下载素材（图片/视频） → 单首视频合成（固定模板）→ 按规则混排 → 拼接长视频**。

> ⚠️ **合规提醒**：本工具仅供个人学习与本地使用。音乐/素材版权归原权利人所有，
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
│   │   │   ├── wallpaper/  # 素材源 (pixabay/pexels 图片/视频)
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
| 素材库 | 在线搜索 Pixabay/Pexels 图片/视频、本地导入、按主题筛选 |
| 模板 | 字幕/标题/进度条样式管理 |
| 片段 | 单首视频合成（选歌曲+素材+模板+宽高比+模式） |
| 混排 | 按规则编排片段、生成长视频 |
| 任务 | 所有异步任务实时进度（SSE 推送） |

## 开发路线图

- ✅ **阶段 0** — 脚手架
- ✅ **阶段 1** — 单首合成管线（LRC→ASS→FFmpeg，含字幕/标题/进度条）
- ✅ **阶段 2** — 混排引擎（规则筛选 + 拼接 + xfade 转场）
- ✅ **阶段 3** — 增强（批量合成、拖拽编排、高潮检测）
- ✅ **阶段 4** — 网易云在线爬取 + LLM 高潮检测
  - **网易云 provider**：纯 Python httpx 直连，搜索/详情/歌词/音频下载全链路
  - **高潮检测双模式**：energy（numpy 能量法）/ llm（LLM 语义判断，需 LLM_API_KEY）
- ✅ **阶段 5** — 批量流水线
  - **一键全自动**：搜索下载 → 批量合成 → 自动混排 → 输出长视频
  - 可复用模板（关键词/数量/宽高比/模式/转场），实时进度

## 核心功能

### 流水线（一键出片）
配置好模板（关键词+数量+宽高比+模式+转场），点一下「一键执行」：
自动完成 搜索下载 → 批量合成 → 混排拼接 → 输出长视频。
进度实时显示在卡片和任务页。

### 音乐源
- **网易云在线爬取**：搜索 → 自动下载音频 + LRC 歌词 + 元数据（含逐字 YRC）
- **本地导入**：mp3/wav/flac 等 + 同名 .lrc 自动关联

### 视频合成
- 单首合成：音频 + 动态背景 + 逐行歌词字幕 + 标题 + 进度条
- 背景来源：素材视频循环 / 图片 Ken Burns 动态 / 渐变兜底
- 双宽高比：16:9 (1920×1080) / 9:16 (1080×1920)

### 高潮检测（截取副歌）
- `energy` 模式：numpy RMS 能量峰值法（默认，无外部依赖）
- `llm` 模式：把歌词+歌曲信息喂给 LLM 判断副歌位置（更懂音乐结构）
- 在 `backend/.env` 用 `CHORUS_DETECT_MODE` 切换

### 混排
- 多维度筛选（风格/歌手/热度/标签）+ 4 种排序 + 拖拽自定义顺序
- 拼接：concat（最快）/ fade / xfade（交叉淡化，推荐）

### 硬件加速（NVENC）
- 自动探测 NVIDIA NVENC（RTX GPU），不支持时降级 CPU libx264
- 启动时实际编码测试验证（不只查列表，避免驱动不匹配的误判）
- 默认 h264_nvenc preset p4，所有合成/拼接统一走硬件编码
- 通过 `VIDEO_ENCODER` 配置：`auto`(默认)/`nvenc`/`libx264`/具体编码器名

## 配置说明

关键配置项（`backend/.env`）：

| 配置 | 说明 |
|---|---|
| `FFMPEG_BIN` | ffmpeg 路径（需带 libass） |
| `VIDEO_ENCODER` | 视频编码器：`auto`(默认,优先NVENC) / `nvenc` / `libx264` |
| `MAX_RENDER_CONCURRENCY` | 合成任务并发上限 |

### 启用 LLM 高潮检测

1. 在智谱开放平台获取 API Key
2. 填入 `backend/.env`：
   ```
   LLM_API_KEY=你的key
   CHORUS_DETECT_MODE=llm
   ```
3. 重启后端，截取高潮时 LLM 会根据歌词语义定位副歌

## 许可与版权

代码采用 MIT 协议。但**音乐/素材的版权归属原权利人**，
使用者需自行确保使用方式合法合规。详见 [docs/compliance.md](docs/compliance.md)。
