"""Agent 编排模型：会话 + 消息 + 节目单。

支持多轮对话体验：
- AgentSession：一次完整的 Agent 会话（含配置和状态）
- AgentMessage：会话中的每条消息（用户/Agent/工具/系统）
- VideoProgram：Agent 产出的视频节目单
"""
from __future__ import annotations

from sqlalchemy import ForeignKey, String, Text, Float, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, PKMixin, TimestampMixin


class AgentSession(Base, PKMixin, TimestampMixin):
    """一次 Agent 对话会话。

    用户可多轮交互：发送消息 → Agent 回复（流式 + 卡片）→ 用户响应卡片 →
    Agent 继续执行 → ... 直到完成或取消。
    """
    __tablename__ = "agent_sessions"

    # 会话标题（自动从首条消息截取或用户自定义）
    title: Mapped[str] = mapped_column(String(128), default="新对话")

    # 用户原始意图/主题
    goal: Mapped[str] = mapped_column(Text)

    # 偏好配置
    ratio: Mapped[str] = mapped_column(String(8), default="16:9")
    mode: Mapped[str] = mapped_column(String(16), default="full")

    # 当前活跃的 orchestrator task_id（用于取消/状态查询）
    active_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # 状态：idle / running / waiting_card / done / error / cancelled
    status: Mapped[str] = mapped_column(String(16), default="idle", index=True)

    # 错误信息
    error: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    # 最终结果摘要 JSON
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class AgentMessage(Base, PKMixin, TimestampMixin):
    """会话中的一条消息。

    role: user | assistant | tool | system
    card_id: 关联的交互卡片 ID（如果该消息包含卡片）
    """
    __tablename__ = "agent_messages"

    session_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("agent_sessions.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )

    # 序号（按时间顺序）
    seq: Mapped[int] = mapped_column(Integer, default=0)

    role: Mapped[str] = mapped_column(String(16))
    # user / assistant / tool / system

    content: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 推理模型（DeepSeek-R1 / GLM-4.5 等）的思维链，回传给 API 用，不展示给用户
    reasoning_content: Mapped[str | None] = mapped_column(Text, nullable=True)

    # assistant 消息可能带有 tool_calls
    tool_calls_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    # tool 消息的 call_id（对应 assistant 的 tool_call.id）
    tool_call_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # 关联的交互卡片（assistant 发出的确认卡片）
    card_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    card_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    card_data_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 用户对卡片的响应
    card_response_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 工具调用状态（用于 UI 展示：running / success / error）
    tool_status: Mapped[str | None] = mapped_column(String(16), nullable=True)


class VideoProgram(Base, PKMixin, TimestampMixin):
    """Agent 产出的视频节目单。

    包含视频元数据（标题/简介/标签/封面提示词）和歌曲编排列表。
    执行完成后关联到 MixProject（最终产物）。
    """
    __tablename__ = "video_programs"

    # 关联的 Agent 会话
    agent_session_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("agent_sessions.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )

    # 视频元数据
    title: Mapped[str] = mapped_column(String(256))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 标签 JSON 数组：["华语","周杰伦","热门"]
    tags_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 封面图方案（提示词/概念描述，供后续图片生成使用）
    cover_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 歌曲编排 JSON
    program_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 宽高比
    ratio: Mapped[str] = mapped_column(String(8), default="16:9")

    # 关联最终产物
    mix_project_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("mix_projects.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    output_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    total_duration: Mapped[float | None] = mapped_column(Float, nullable=True)

    # 状态：draft / executing / ready / error
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    error: Mapped[str | None] = mapped_column(String(1024), nullable=True)
