# LX_SmartMixroll 架构设计

## 1. 总体架构

单机单进程，无外部服务（不依赖 Redis/Celery/Docker）。

```
前端 React (Vite + TS + Ant Design)
    │  HTTP / SSE
    ▼
FastAPI 单进程 (async)
├─ REST API（CRUD + 任务触发）
├─ SSE 端点（/jobs/stream/events，实时进度推送）
└─ TaskManager（进程内 asyncio 任务编排）
   ├─ 爬取任务（httpx 异步 / yt-dlp 子进程）
   ├─ 单首合成（ffmpeg 子进程 + libass 字幕烧录）
   └─ 混排拼接（ffmpeg concat demuxer + xfade 转场）
────────────────────────────────────
SQLite（元数据 + 任务状态，单文件）
文件系统（媒体：音频/素材/片段/成片）
```

**为什么不上消息队列？** 本地单机单用户场景下，asyncio 协程 + ffmpeg 子进程已能实现
"非阻塞 + 实时进度 + 并发控制"，引入 Redis/Celery 只会增加部署复杂度。
TaskManager 提供了等价能力：异步提交、并发上限、SSE 广播、重启恢复。

## 2. 核心模块

### 2.1 TaskManager (`app/tasks/task_manager.py`)

替代 Celery 的轻量编排器，是整个后端的命脉。

- **submit(type, payload)** → 入库 Job(pending) + 创建 asyncio.Task
- 每个任务类型有独立的 `asyncio.Semaphore` 限并发：
  - render 类 → `MAX_RENDER_CONCURRENCY`（默认 2，防 CPU 打满）
  - crawl 类 → `MAX_CRAWL_CONCURRENCY`（默认 3）
- ffmpeg 通过 `asyncio.create_subprocess_exec` 异步运行，解析 stderr 中的
  `time=` 行实时算进度，回调 `update_progress` → 写库 + SSE 广播
- **重启恢复**：lifespan 启动时扫描 `status=running` 的 Job 标记为 `interrupted`

### 2.2 Provider 可插拔接口 (`app/services/providers/`)

```python
class MusicProvider(Protocol):
    async def search(self, keyword: str, limit: int) -> list[SongMeta]: ...
    async def download(self, meta: SongMeta, dest_dir: str) -> DownloadResult: ...
```

注册到全局 registry，前端按 `source` 字段筛选。一期实现：
- `netease`（主，含歌词）— 接 NeteaseCloudMusicApi 本地 Node 服务
- `local`（本地导入兜底）
- `ytdlp`（yt-dlp 兜底，元数据质量参差）

### 2.3 单首合成管线 (阶段 1)

输入：音频 + 壁纸视频(循环) + LRC + 模板 → MP4

```
                    ┌─ LRC ──→ Jinja2 渲染 ──→ ASS 字幕文件
音频 + 壁纸 + ASS ──┤
                    └─→ ffmpeg (字幕烧录 + drawtext + drawbox) ──→ MP4
```

- 壁纸循环：`-stream_loop -1 -i wallpaper.mp4` + 按音频时长 `-t` 裁剪
- 字幕烧录：`-vf subtitles=clip.ass:force_style=...`（依赖 libass，已确认 ffmpeg 支持）
- 标题/进度条：`drawtext` / `drawbox` filter
- **双宽高比**：同一模板配 `16:9` 和 `9:16` 两套 layout，一次合成两版

### 2.4 混排引擎 (阶段 2)

```python
class MixRule:
    filter: dict        # source/artist/style/theme/tags/heat 组合筛选
    sort: str           # heat_desc / random / title_asc / custom
    custom_order: list  # clip_id 列表，仅 sort=custom 时生效
    max_count: int
    max_total_duration: float
```

筛选 → 排序 → 数量/总时长截断 → 生成 MixItem 列表 →
ffmpeg `concat demuxer` 拼接（同规格直接 concat）+ 可选 `xfade` 转场。

### 2.5 高潮检测 (阶段 4，可选)

librosa 算频谱能量峰值 + 副歌常见结构启发式 → 输出 `[start, end]` 区间；
无歌词时回退到歌曲 30%~70% 区间作为副歌候选。

## 3. 数据模型

### Song（歌曲）
| 字段 | 说明 |
|---|---|
| source / source_id | 来源标识（netease/local/ytdlp + 各源内部 id） |
| title / artist / album | 元数据 |
| duration | 秒 |
| style / theme / tags | 分类（混排筛选/排序依据） |
| heat | 热度（越大越热，排序用） |
| audio_path / lrc_path / lrc_format | 本地资源（lrc_format: lrc/yrc） |
| status | pending / ready / error |

### Wallpaper（素材：图片/视频）
源信息（source/url/cover）+ 本地信息（local_path/duration/width/height）+ 分类（theme/tags）+ status。
在线来源为 Pixabay（图片/视频），也支持本地导入。

### Template（模板）
- `ratios`: 支持的宽高比列表
- `layout_json`: 各宽高比下标题/字幕/进度条的位置与样式配置；顶层可选 `"font": {"family": ...}` 锁定字体（如日语模板指定 Noto Serif JP），渲染时字幕与标题统一使用该字体
- `ass_template`: ASS 字幕 Jinja2 模板
- `transitions_json`: 转场配置
- 内置种子模板：`默认模板`（飞花宋体）、`日语模板`（Noto Serif JP，锁定日语字体）
- 字体回退：模板未锁定字体时，若歌词/标题含假名（日语）自动使用日语字体（`app/services/render/fonts.py`）；LRC 解码支持 utf-8 / shift_jis / gbk
- 中日混合文本（如「うっせぇわ/烦死了」「紅蓮華」）按字形覆盖逐段回退（`split_font_runs`）：封面 PIL 绘制与 drawtext 标题分段用各自字体，字幕由 libass 自动回退

### Clip（单首成品）
song_id + wallpaper_id + template_id + ratio + mode(full/high_chorus) → path + status。

### MixProject / MixItem（混排项目）
- MixProject: name + ratio + rule_json + output_path + status
- MixItem: project_id + clip_id + order + transition（项目内片段顺序）

### Job（任务记录）
type(crawl_song/crawl_wallpaper/render_clip/render_mix) + status + progress +
payload_json + result_json + error + 时间戳。

## 4. API 概览

所有 API 在 `/api/v1` 前缀下，完整文档见 `http://127.0.0.1:8000/docs`。

| 资源 | 主要端点 |
|---|---|
| songs | GET/POST search / POST import-local / PATCH / DELETE |
| wallpapers | GET / POST search / DELETE |
| templates | GET / POST / PATCH / DELETE |
| clips | GET / POST render / DELETE |
| mix | GET / POST / POST render / PATCH items / DELETE |
| jobs | GET / POST / POST cancel / **GET stream/events (SSE)** |

### SSE 进度推送

`GET /api/v1/jobs/stream/events`

- 前端用 `EventSource` 订阅
- 后端每 15s 发心跳防断连
- 事件格式：`data: {"job_id":..., "status":..., "progress":..., "message":...}`

## 5. 媒体存储布局

```
backend/data/
├── app.db              # SQLite 数据库
├── audio/              # 下载的音乐音频
├── lrc/                # 歌词文件
├── wallpapers/         # 壁纸视频
├── clips/              # 单首合成成品
├── outputs/            # 混排长视频成品
└── thumbnails/         # 缩略图
```

存储位置可在 `backend/.env` 的 `MEDIA_ROOT` 修改（可改绝对路径指向 F 盘大目录）。
