"""ConversationOrchestrator：多轮对话 Agent 编排器。

核心变化（从一次性命令到多轮会话）：
- msg_in 队列接收用户消息（支持执行中发送纠正指令）
- events_out 队列推送 SSE 事件（流式 thinking + 工具调用 + 卡片）
- 卡片系统：弹出交互卡片 → 等待用户响应 → 继续执行
- 可取消：cancel() 设置标志，循环在每步检查

生命周期：
  1. create(session_id) → orchestrator 实例
  2. orchestrate() 作为后台 asyncio.Task 启动
  3. 用户发消息 → msg_in.put(msg)
  4. Agent 流式回复 → events_out 推送给 SSE
  5. 需要确认 → emit card → await card_response Event
  6. 完成/取消 → events_out.put({"type":"done"})
"""
from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import sqlalchemy as sa

from app.core.logging import get_logger
from app.services.agent.llm_client import LLMClient, get_llm_client
from app.services.agent.tools import ToolRegistry, tool_registry

logger = get_logger(__name__)

# ── 系统提示词 ──

SYSTEM_PROMPT = """你是一个音乐视频节目导演 AI 助手。你可以通过多轮对话帮助用户编排一期音乐视频节目。

## 你的能力
- **search_songs**: 搜索歌曲
- **get_hot_songs**: 获取热门歌曲/排行榜
- **download_song**: 下载歌曲音频+歌词
- **check_song_cache**: 查询本地已缓存的歌曲
- **check_clip_cache**: 查询已有合成片段（可直接复用）
- **render_clip**: 合成音乐视频片段
- **create_mix_project**: 拼接长视频
- **generate_publish_info**: 一键生成视频发布信息（标题/简介/标签，由文案模型生成）
- **generate_cover**: 一键生成封面图（横屏/竖屏/4:3 三版，由视频截图自动拼图）
- **publish_video**: 一键发布视频到平台（当前支持 B站，浏览器自动化上传+投稿）
- **list_songs**: 列出曲库歌曲
- **list_wallpapers**: 列出可用壁纸

## 交互规则
1. **先确认再执行**：搜索到歌曲后，先列出候选让用户选择，不要直接全部下载
2. **报告缓存命中**：告诉用户哪些歌曲已有缓存可以复用
3. **展示节目单**：在执行合成前，展示完整节目单让用户确认
4. **进度透明**：每完成一步都要说明当前进度
5. **处理错误**：单首歌失败不中断，用候选替换
6. **收尾发布素材**：拼接长视频(create_mix_project)成功后，主动调用 generate_publish_info 和
   generate_cover 为视频生成发布标题/简介/标签和封面图——这是为后续一键发布到 B站/抖音做准备，
   不要自己凭空编写发布文案。两者互不依赖，建议连续调用。
7. **发布需用户确认**：发布素材生成完毕后，**询问用户是否立即发布到 B站**（如「是否现在发布到B站？」），
   得到明确确认后再调用 publish_video。发布前用 simple_confirm 卡片确认最稳妥。
   注意 publish_video 要求账号已在前端发布页面扫码登录——若返回未登录错误，提示用户先去登录。
8. **自然对话**：用中文交流，语气友好

## 卡片使用
当需要用户确认时，在回复中用以下格式发出卡片：

对于歌曲选择：
<!--CARD:song_selection-->
{"title": "请选择歌曲", "songs": [{"source_id":"...","title":"...","artist":"...","heat":100,"duration":234}, ...], "min_select": 1, "max_select": 20}
<!--ENDCARD-->

对于节目单确认：
<!--CARD:program_confirm-->
{"title": "节目单预览", "program_name": "...", "ratio": "16:9", "mode": "full", "songs": [{"title":"...","artist":"...","status":"cached|need_download","duration":234}, ...], "total_duration": 2340}
<!--ENDCARD-->

对于元数据审核：
<!--CARD:metadata_review-->
{"title": "...", "description": "...", "tags": ["...","..."], "cover_prompt": "..."}
<!--ENDCARD-->

对于简单确认：
<!--CARD:simple_confirm-->
{"question": "确认开始合成？", "detail": "共9首歌，预计耗时15分钟"}
<!--ENDCARD-->

完成所有操作后，输出最终节目单：
<!--RESULT-->
{"title": "...", "description": "...", "tags": [...], "cover_prompt": "...", "program": [...], "mix_project_id": "...", "output_path": "..."}
<!--ENDRESULT-->
"""

# 最多 ReAct 循环轮次
MAX_TURNS = 40

# ── Orchestrator 注册表（供 API 层查找活跃会话）──
_active_orchestrators: dict[str, "ConversationOrchestrator"] = {}


def get_orchestrator(session_id: str) -> "ConversationOrchestrator | None":
    return _active_orchestrators.get(session_id)


def remove_orchestrator(session_id: str) -> None:
    _active_orchestrators.pop(session_id, None)


# ── Orchestrator ──


class ConversationOrchestrator:
    """多轮对话编排器。每个活跃会话一个实例。"""

    def __init__(
        self,
        session_id: str,
        llm: LLMClient | None = None,
        tools: ToolRegistry | None = None,
    ) -> None:
        self.session_id = session_id
        self.llm = llm or get_llm_client()
        self.tools = tools or tool_registry

        # 用户输入队列
        self.msg_in: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        # SSE 事件输出队列
        self.events_out: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

        # 卡片响应机制
        self._card_event: asyncio.Event = asyncio.Event()
        self._card_response: dict[str, Any] | None = None
        self._current_card_id: str | None = None

        # 取消标志
        self._cancelled: bool = False
        # 致命错误标志：_react_loop 内 LLM 调用彻底失败后置位，
        # _run_loop 检测到此标志后退出，避免继续阻塞在 msg_in.get()。
        self._failed: bool = False
        # 后台 task 引用
        self._task: asyncio.Task | None = None

        # LLM 对话历史（system prompt + 从 DB 加载的历史）
        # 延迟到 start() 里异步加载，避免 __init__ 触发同步 IO
        self._messages: list[dict[str, Any]] = []
        self._messages_loaded: bool = False
        # 下一条消息的序号（从 DB 现有最大 seq 推算）
        self._next_seq: int = 1

    # ── 公共 API ──

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def is_waiting_card(self) -> bool:
        return self._current_card_id is not None

    @property
    def current_card_id(self) -> str | None:
        return self._current_card_id

    async def start(self) -> None:
        """启动后台编排任务。"""
        if self.is_running:
            return
        # 首次启动时从 DB 加载历史消息，重建 _messages（崩溃/重启可恢复）
        if not self._messages_loaded:
            await self._load_messages()
            self._messages_loaded = True
        self._cancelled = False
        self._failed = False
        _active_orchestrators[self.session_id] = self
        self._task = asyncio.create_task(self._run_loop())
        logger.info(
            "[orchestrator %s] 已启动（历史 %d 条消息）",
            self.session_id, len(self._messages),
        )

    async def cancel(self) -> None:
        """取消当前执行。

        会等待后台 task 结束，但最多等 5 秒——避免删除/取消请求被卡死的 LLM
        流式调用无限期拖住（task 仍被 cancel，只是不再阻塞调用方）。
        """
        self._cancelled = True
        # 如果正在等卡片响应，触发取消
        if self._current_card_id:
            self._card_response = {"action": "cancel"}
            self._card_event.set()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                # 限时等待：删除会话等场景不能被卡死的 LLM 流拖死
                await asyncio.wait_for(asyncio.shield(self._task), timeout=5.0)
            except asyncio.TimeoutError:
                logger.warning(
                    "[orchestrator %s] cancel 等待 task 超时（5s），不再阻塞", self.session_id,
                )
            except asyncio.CancelledError:
                pass
            except Exception as e:
                # task 内部异常不影响取消流程
                logger.debug("[orchestrator %s] cancel 时 task 抛出: %s", self.session_id, e)
        await self._emit({"type": "cancelled"})
        remove_orchestrator(self.session_id)
        logger.info("[orchestrator %s] 已取消", self.session_id)

    async def _fail(self, reason: str) -> None:
        """致命错误终止：LLM 调用彻底失败后调用。

        与 recoverable 的「放弃本轮、等待用户重发」不同：这里历史本身违规
        （如 provider 不接受 role=tool），重发消息也救不回来——必须终止会话，
        emit error 让前端停止转圈、显示明确失败，并把会话状态落库为 error，
        用户在「已停止」的状态下基于已有对话修正（删除重做 / 换 provider）。
        """
        self._failed = True
        await self._emit({
            "type": "error",
            "error": f"LLM 调用失败，已停止：{reason}",
            "recoverable": False,
        })
        await self._set_session_status("error", error=reason[:1000])

    async def send_message(self, content: str) -> None:
        """发送用户消息到队列。"""
        await self.msg_in.put({"role": "user", "content": content})

    async def respond_card(self, card_id: str, response: dict[str, Any]) -> None:
        """响应交互卡片。"""
        if card_id != self._current_card_id:
            logger.warning("卡片 ID 不匹配: %s != %s", card_id, self._current_card_id)
            return
        self._card_response = response
        self._card_event.set()

    # ── 事件循环 ──

    async def _run_loop(self) -> None:
        """主循环：消费 msg_in，驱动 LLM。"""
        try:
            while not self._cancelled:
                # 等待用户输入
                user_msg = await self.msg_in.get()
                self._messages.append(user_msg)

                # 驱动 ReAct 循环
                await self._react_loop()

                # _react_loop 内发生致命错误（如 LLM 协议违规）已通过 _fail 终止：
                # 退出主循环，避免继续阻塞在 msg_in.get() 让前端永远显示「运行中」。
                if self._failed:
                    break

                # 检查是否需要等待卡片
                if self._current_card_id:
                    await self._emit({"type": "status", "status": "waiting_card"})
                    await self._card_event.wait()
                    self._card_event.clear()

                    card_resp = self._card_response or {}
                    card_id = self._current_card_id
                    self._current_card_id = None
                    self._card_response = None

                    if card_resp.get("action") == "cancel":
                        await self._emit({"type": "cancelled"})
                        break

                    # 把卡片响应作为用户消息追加
                    card_user_msg = {
                        "role": "user",
                        "content": f"[卡片 {card_id} 响应]: {json.dumps(card_resp, ensure_ascii=False)}",
                    }
                    self._messages.append(card_user_msg)
                    await self._persist_message(card_user_msg)
                    # 继续 ReAct 循环
                    await self._react_loop()
                    if self._failed:
                        break

        except asyncio.CancelledError:
            await self._emit({"type": "cancelled"})
        except Exception as e:
            logger.exception("[orchestrator %s] 异常", self.session_id)
            await self._emit({"type": "error", "error": str(e), "recoverable": False})
            await self._set_session_status("error", error=str(e)[:1000])
        finally:
            self._current_card_id = None
            remove_orchestrator(self.session_id)

    async def _react_loop(self) -> None:
        """ReAct 循环：调用 LLM → 执行工具 → 循环。"""
        tools_openai = self.tools.list_openai()

        for turn in range(MAX_TURNS):
            if self._cancelled:
                break

            # 调用 LLM（流式），带自动重试。
            # 推理模型偶发返回 400（如历史里某轮 reasoning 缺失），重试能恢复会话，
            # 避免一次网络/协议抖动就废掉整个长对话。
            await self._emit({"type": "thinking_start"})
            full_content = ""
            full_reasoning = ""
            tool_calls_acc: dict[int, dict[str, Any]] = {}
            llm_failed = False

            for attempt in range(1, 4):  # 最多 3 次
                full_content = ""
                full_reasoning = ""
                tool_calls_acc = {}
                try:
                    # 发送前清洗历史：会话运行中工具调用被取消/异常打断，
                    # 可能留下「assistant 带 tool_calls 但缺 tool 响应」的残缺
                    # 历史，直接发给 provider 会被 400 拒绝：
                    #   "An assistant message with 'tool_calls' must be followed
                    #    by tool messages responding to each 'tool_call_id'."
                    # 每轮发送前都清洗一次（成本极低），保证协议配对完整。
                    send_messages = _sanitize_messages_for_llm(self._messages)

                    # 上下文压缩：长对话历史 token 爆炸会导致 provider 拒绝
                    # （429 / 超长）。压缩只作用于发送副本，不改 _messages 本体。
                    send_messages = await self._maybe_compact(send_messages)

                    async for chunk in self.llm.chat_stream(
                        send_messages, tools=tools_openai, temperature=0.3,
                    ):
                        if self._cancelled:
                            break
                        if chunk["type"] == "text":
                            full_content += chunk["content"]
                            await self._emit({"type": "thinking", "text": chunk["content"]})
                        elif chunk["type"] == "reasoning":
                            # 推理模型的思维链，累加保存以便回传，不直接展示给用户
                            full_reasoning += chunk["content"]
                        elif chunk["type"] == "tool_call":
                            idx = chunk["index"]
                            if idx not in tool_calls_acc:
                                tool_calls_acc[idx] = {
                                    "id": chunk.get("id", ""),
                                    "type": "function",
                                    "function": {"name": "", "arguments": ""},
                                }
                            if chunk.get("id"):
                                tool_calls_acc[idx]["id"] = chunk["id"]
                            if chunk.get("name"):
                                tool_calls_acc[idx]["function"]["name"] += chunk["name"]
                            if chunk.get("arguments"):
                                tool_calls_acc[idx]["function"]["arguments"] += chunk["arguments"]
                        elif chunk["type"] == "done":
                            break
                    llm_failed = False
                    break  # 成功，跳出重试
                except Exception as e:
                    llm_failed = True
                    last_err = e
                    logger.warning(
                        "LLM 流式调用失败 (attempt %d/3): %s", attempt, e
                    )
                    # 4xx 是确定性错误（请求格式/历史违反 provider 协议，如
                    # GLM 不接受 role=tool），重试必然失败，立即放弃重试。
                    # 注意：429（限流）不算 fatal，仍可重试退避。
                    if _is_fatal_llm_error(e):
                        logger.warning(
                            "LLM 返回确定性错误（4xx），跳过剩余重试，将终止本轮"
                        )
                        break
                    if attempt < 3:
                        # 429 限流用更长的退避（给 provider 喘息时间）；
                        # 其它瞬时错误用线性退避
                        delay = _retry_delay(e, attempt)
                        logger.info("将在 %.1fs 后重试", delay)
                        await asyncio.sleep(delay)

            if llm_failed:
                # 失败后必须真正终止 orchestrator：
                # 之前的实现只是 return 放弃本轮 ReAct，但 _run_loop 会继续
                # 阻塞在 msg_in.get()，is_running 仍为 True，前端永远显示「运行中」。
                # 对于确定性错误（历史消息违反 provider 协议），重发消息也救不回来，
                # 因为违规的历史仍在；必须终止会话，让用户看到明确失败并有机会修正。
                logger.error("LLM 流式调用最终失败: %s", last_err)
                await self._fail(str(last_err))
                return  # 跳出 _react_loop；_fail 已触发 _run_loop 结束

            await self._emit({"type": "thinking_done"})

            if self._cancelled:
                break

            # 检查卡片标记（在 content 中）
            card = _extract_card(full_content)
            if card:
                # 保存 assistant 消息（去掉卡片标记部分）
                clean_content = _strip_card_markers(full_content)
                asst_msg = _make_assistant_msg(clean_content, full_reasoning)
                self._messages.append(asst_msg)
                await self._persist_message(asst_msg)
                # 发出卡片
                self._current_card_id = card["card_id"]
                await self._emit({
                    "type": "card",
                    "card_id": card["card_id"],
                    "card_type": card["card_type"],
                    "data": card["data"],
                })
                return  # 暂停等待用户响应

            # 检查最终结果标记
            final = _extract_result(full_content)
            if final:
                clean_content = _strip_result_markers(full_content)
                asst_msg = _make_assistant_msg(clean_content, full_reasoning)
                self._messages.append(asst_msg)
                await self._persist_message(asst_msg)
                # 把结构化成果作为一条「成果卡片」消息落库：
                # done 事件本身不落库，刷新/切回会话后前端仍可通过这条 card 消息
                # 重新渲染成果卡片（节目单 / 输出文件等）。
                # 不加入 _messages——那是喂给 LLM 的历史，成果已由上面的
                # assistant 文本消息表达，无需重复。
                result_card_id = f"result_{uuid.uuid4().hex[:8]}"
                await self._persist_message({
                    "role": "assistant",
                    "card_id": result_card_id,
                    "card_type": "result",
                    "card_data": final,
                })
                await self._emit({"type": "done", "program": final})
                return

            # 处理 tool_calls（按 index 排序，保证多工具调用顺序稳定）
            tool_calls = [tool_calls_acc[i] for i in sorted(tool_calls_acc)]
            if tool_calls:
                # 保存 assistant 消息
                asst_msg = _make_assistant_msg(
                    full_content.strip() or None,
                    full_reasoning,
                    tool_calls=tool_calls,
                )
                self._messages.append(asst_msg)
                await self._persist_message(asst_msg)

                for tc in tool_calls:
                    fn = tc["function"]
                    tool_name = fn["name"]
                    try:
                        args = json.loads(fn["arguments"]) if fn["arguments"] else {}
                    except json.JSONDecodeError:
                        args = {}

                    # 取消：为还没执行的工具补合成 tool 响应，避免历史里留下
                    # 「assistant 带 N 个 tool_calls，但 tool 响应不足 N 条」的
                    # 残缺记录——否则下次重放历史时 LLM 会 400。
                    if self._cancelled:
                        cancel_msg = {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": json.dumps(
                                {"error": "已取消，未执行"}, ensure_ascii=False
                            ),
                        }
                        self._messages.append(cancel_msg)
                        await self._persist_message(cancel_msg)
                        continue

                    await self._emit({
                        "type": "tool_start",
                        "tool": tool_name,
                        "summary": _tool_summary(tool_name, args),
                    })

                    result_str = await self.tools.call(tool_name, args)
                    try:
                        result_obj = json.loads(result_str)
                    except json.JSONDecodeError:
                        result_obj = {"raw": result_str}

                    # 成功判定：优先看显式的 success 字段；
                    # 否则回退到「result 里有没有非空 error」。
                    # 注意不能简单用 "error" not in result_obj——很多 handler 在
                    # 成功时也会带 "error": None 这个 key，会导致下载成功却被判失败。
                    success = _is_tool_success(result_obj)
                    await self._emit({
                        "type": "tool_end",
                        "tool": tool_name,
                        "success": success,
                        "result": result_obj,
                    })

                    tool_msg = {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": result_str,
                    }
                    self._messages.append(tool_msg)
                    await self._persist_message(tool_msg)

                continue  # 继续 ReAct 循环

            # 没有 tool_calls，没有卡片，没有结果 — 纯文本回复
            if full_content.strip():
                asst_msg = _make_assistant_msg(full_content, full_reasoning)
                self._messages.append(asst_msg)
                await self._persist_message(asst_msg)
                await self._emit({"type": "message", "text": full_content})
            return  # 等待下一条用户消息

    # ── 内部 ──

    async def _maybe_compact(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """发送前做上下文压缩。超阈值时两阶段压缩，否则原样返回。

        返回的总是可安全发给 LLM 的消息列表（已清洗 + 可能已压缩）。
        不修改入参 messages。
        """
        from app.core.config import settings
        from app.services.agent.context import (
            compact_messages, estimate_tokens, replace_early_with_summary,
        )

        max_tokens = settings.AGENT_CONTEXT_MAX_TOKENS
        est = estimate_tokens(messages)
        if est <= max_tokens:
            return messages

        logger.info(
            "[orchestrator %s] 历史超阈值（%d > %d tokens），启动压缩",
            self.session_id, est, max_tokens,
        )
        # 阶段一：折叠 tool 返回；阶段二判断是否需要 LLM 摘要
        folded, early = compact_messages(
            messages,
            max_tokens=max_tokens,
            keep_recent=settings.AGENT_CONTEXT_KEEP_RECENT,
            tool_fold_chars=settings.AGENT_CONTEXT_TOOL_FOLD,
        )
        folded_tokens = estimate_tokens(folded)

        if early and folded_tokens > max_tokens:
            # 阶段二：LLM 摘要早期对话
            summary = await self._summarize_history(early)
            if summary:
                compacted = replace_early_with_summary(
                    folded, settings.AGENT_CONTEXT_KEEP_RECENT, summary,
                )
                after = estimate_tokens(compacted)
                logger.info(
                    "[orchestrator %s] 压缩完成：%d → %d tokens（LLM 摘要 %d 条）",
                    self.session_id, est, after, len(early),
                )
                await self._emit({"type": "status", "status": "context_compacted"})
                return compacted
            # 摘要失败，降级为只用阶段一
            logger.warning("[orchestrator %s] LLM 摘要失败，仅用阶段一折叠", self.session_id)

        after = estimate_tokens(folded)
        logger.info(
            "[orchestrator %s] 压缩完成：%d → %d tokens（仅折叠 tool 返回）",
            self.session_id, est, after,
        )
        if after < est:
            await self._emit({"type": "status", "status": "context_compacted"})
        return folded

    async def _summarize_history(self, early_messages: list[dict[str, Any]]) -> str | None:
        """调 LLM 把早期对话摘要成一段文字。失败返回 None。

        用 chat_simple（非流式、无工具），快速生成。失败只记日志不抛——
        压缩是优化手段，摘要失败可降级为只用阶段一的折叠结果。
        """
        import json as _json

        # 把早期消息拼成纯文本喂给摘要模型
        lines: list[str] = []
        for m in early_messages:
            role = m.get("role", "?")
            content = m.get("content") or ""
            # 折叠掉超长内容，控制摘要输入体积
            if len(content) > 500:
                content = content[:500] + "…"
            lines.append(f"[{role}] {content}")
        history_text = "\n".join(lines)

        prompt = (
            "你是对话压缩助手。下面是 AI 视频导演与用户的较早对话片段。"
            "请用中文压缩成一段 200 字以内的摘要，保留：用户的核心意图和需求、"
            "已经做了哪些关键操作（下载/合成/生成了什么）、已确定的偏好（宽高比/转场/选歌等）、"
            "尚未完成的待办。不要罗列细节，只保留对后续对话有用的关键信息。"
        )
        try:
            summary = await self.llm.chat_simple(
                prompt, history_text, temperature=0.3, max_tokens=512,
            )
            return summary.strip() or None
        except Exception as e:
            logger.warning("[orchestrator %s] 生成历史摘要失败: %s", self.session_id, e)
            return None

    async def _emit(self, event: dict[str, Any]) -> None:
        """推送 SSE 事件到输出队列。"""
        try:
            self.events_out.put_nowait(event)
        except asyncio.QueueFull:
            logger.warning("事件队列满，丢弃事件: %s", event.get("type"))

    # ── 消息持久化（崩溃/重启后可恢复对话）──

    async def _load_messages(self) -> None:
        """从 DB 加载历史消息，重建 _messages。

        system prompt 总是第一条；之后按 seq 顺序回放 user/assistant/tool。
        这样 orchestrator 重启（或后端重启后用户继续发消息）时，LLM 能拿到
        完整上下文，不必从头来过。
        """
        self._messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        try:
            from app.db.session import db_session
            from app.models import AgentMessage

            async with db_session() as db:
                rows = (
                    await db.execute(
                        sa.select(AgentMessage)
                        .where(AgentMessage.session_id == self.session_id)
                        .order_by(AgentMessage.seq.asc())
                    )
                ).scalars().all()

            for m in rows:
                # 跳过纯展示型卡片消息（如成果卡片 result）：它只是给前端渲染
                # 用的结构化记录，对应的真实 assistant 文本已单独入库。
                # 若回放给 LLM 会变成 content=None 的空 assistant 消息，
                # 可能触发 provider 400。
                if m.card_type == "result":
                    self._next_seq = max(self._next_seq, m.seq + 1)
                    continue
                self._messages.append(_db_row_to_message(m))
                self._next_seq = max(self._next_seq, m.seq + 1)
            # 加载后清洗：修复 tool_calls / tool 响应的配对。
            # 会话中断/崩溃/取消可能留下违反 OpenAI 协议的历史（assistant 带
            # tool_calls 但缺对应 tool 响应），直接发给 LLM 会被拒并返回 400：
            #   "An assistant message with 'tool_calls' must be followed by tool
            #    messages responding to each 'tool_call_id'."
            before = len(self._messages)
            self._messages = _sanitize_messages_for_llm(self._messages)
            repaired = len(self._messages) - before
            if repaired:
                logger.info(
                    "[orchestrator %s] 历史清洗：补 %d 条缺失的 tool 响应",
                    self.session_id, repaired,
                )
        except Exception as e:
            logger.warning(
                "[orchestrator %s] 加载历史消息失败（将从空会话开始）: %s",
                self.session_id, e,
            )

    async def _persist_message(self, msg: dict[str, Any]) -> None:
        """把一条消息落库。失败只记日志，不影响对话流程。"""
        try:
            from app.db.session import db_session
            from app.models import AgentMessage

            role = msg.get("role", "assistant")
            row = AgentMessage(
                session_id=self.session_id,
                seq=self._next_seq,
                role=role,
                content=msg.get("content"),
                reasoning_content=msg.get("reasoning_content"),
                tool_calls_json=(
                    json.dumps(msg["tool_calls"], ensure_ascii=False)
                    if msg.get("tool_calls") else None
                ),
                tool_call_id=msg.get("tool_call_id"),
                # 卡片类消息（交互卡片 / 成果卡片）的结构化数据
                card_id=msg.get("card_id"),
                card_type=msg.get("card_type"),
                card_data_json=(
                    json.dumps(msg["card_data"], ensure_ascii=False)
                    if msg.get("card_data") else None
                ),
            )
            self._next_seq += 1
            async with db_session() as db:
                db.add(row)
                await db.commit()
        except Exception as e:
            logger.warning(
                "[orchestrator %s] 持久化消息失败: %s", self.session_id, e
            )

    async def _set_session_status(
        self, status: str, error: str | None = None
    ) -> None:
        """更新会话状态（崩溃/异常后避免永远卡在 running）。"""
        try:
            from app.db.session import db_session
            from app.models import AgentSession

            async with db_session() as db:
                s = await db.get(AgentSession, self.session_id)
                if s:
                    s.status = status
                    if error is not None:
                        s.error = error
                    await db.commit()
        except Exception as e:
            logger.warning(
                "[orchestrator %s] 更新会话状态失败: %s", self.session_id, e
            )


# ── 卡片/结果解析 ──


def _db_row_to_message(m) -> dict[str, Any]:
    """把 AgentMessage 数据库行还原为 LLM 消息 dict。"""
    role = m.role or "assistant"
    msg: dict[str, Any] = {"role": role}

    if role == "tool":
        # tool 消息：tool_call_id + content
        msg["content"] = m.content or ""
        if m.tool_call_id:
            msg["tool_call_id"] = m.tool_call_id
        return msg

    content = m.content
    if content is None:
        content = "" if m.tool_calls_json else None
    msg["content"] = content

    # assistant 带工具调用时必须有 reasoning_content（推理模型硬性约束）
    if m.tool_calls_json:
        msg["reasoning_content"] = m.reasoning_content or ""
        try:
            msg["tool_calls"] = json.loads(m.tool_calls_json)
        except json.JSONDecodeError:
            msg["tool_calls"] = []
    elif m.reasoning_content:
        msg["reasoning_content"] = m.reasoning_content

    return msg


def _sanitize_messages_for_llm(
    messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """修复 tool_calls / tool 响应配对，确保历史不违反 OpenAI 协议。

    OpenAI 硬性约束：每条带 tool_calls 的 assistant 消息之后，必须紧跟对其中
    **每一个** tool_call_id 的 tool 响应；否则下一轮请求会被拒并 400：
        "An assistant message with 'tool_calls' must be followed by tool
         messages responding to each 'tool_call_id'."

    会话被取消/崩溃时（assistant 已入库、tool 响应逐条入库的中途被打断），
    或历史消息持久化失败，都可能留下残缺历史。这里在喂给 LLM 前做兜底清洗：

      1. 收集每条 assistant 的 tool_call_id 期望集合；
      2. 沿历史向后消费连续的 tool 响应去匹配；
      3. 缺失的补一条合成的 tool 响应（{"error":"无响应记录"}）；
      4. 顺带丢弃悬空的 tool 响应（没有匹配 tool_call_id 的）。
    """
    result: list[dict[str, Any]] = []
    pending_ids: list[str] = []  # 当前 assistant 还没被响应的 tool_call_id

    for msg in messages:
        role = msg.get("role")

        if role == "assistant" and msg.get("tool_calls"):
            # 先把上一轮没收尾的 tool_calls 补齐
            result = _flush_pending(result, pending_ids)
            pending_ids = []

            result.append(msg)
            pending_ids = [
                tc.get("id") or ""
                for tc in msg["tool_calls"]
                if tc.get("id")
            ]
            continue

        if role == "tool":
            tc_id = msg.get("tool_call_id") or ""
            if tc_id in pending_ids:
                result.append(msg)
                pending_ids = [x for x in pending_ids if x != tc_id]
            else:
                # 悬空的 tool 响应（找不到对应的 tool_call_id），丢弃
                logger.debug("清洗：丢弃悬空 tool 响应 tool_call_id=%s", tc_id)
            continue

        # 其他角色（system / user / 纯文本 assistant）：先收尾当前 pending
        result = _flush_pending(result, pending_ids)
        pending_ids = []
        result.append(msg)

    # 末尾若还有未响应的，也补齐
    result = _flush_pending(result, pending_ids)
    return result


def _flush_pending(
    messages: list[dict[str, Any]], pending_ids: list[str]
) -> list[dict[str, Any]]:
    """为尚未响应的 tool_call_id 补一条合成 tool 响应。"""
    for tc_id in pending_ids:
        messages.append({
            "role": "tool",
            "tool_call_id": tc_id,
            "content": json.dumps(
                {"error": "无响应记录（历史可能因中断而残缺）"},
                ensure_ascii=False,
            ),
        })
    return messages


def _make_assistant_msg(
    content: str | None,
    reasoning: str = "",
    tool_calls: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """构造 assistant 消息。

    推理模型（DeepSeek-R1/GLM-4.5 等）的硬性约束：**任何带 tool_calls 的
    assistant 消息都必须携带 reasoning_content 字段**（即使本次模型未输出
    思维链也要补空串），否则下一轮请求会被 API 拒绝并返回 400：
        "The `reasoning_content` in the thinking mode must be passed back."

    对非推理模型无副作用（多余字段会被忽略）。
    """
    msg: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        # 关键：带工具调用时强制附 reasoning_content（哪怕空串）
        msg["reasoning_content"] = reasoning or ""
        msg["tool_calls"] = [
            {
                "id": tc["id"],
                "type": "function",
                "function": tc["function"],
            }
            for tc in tool_calls
        ]
    elif reasoning:
        msg["reasoning_content"] = reasoning
    return msg


def _extract_card(text: str) -> dict[str, Any] | None:
    """从 LLM 文本中提取卡片标记。"""
    import re
    m = re.search(r'<!--CARD:(\w+)-->\s*\n?(.*?)\n?\s*<!--ENDCARD-->', text, re.DOTALL)
    if not m:
        return None
    card_type = m.group(1)
    try:
        data = json.loads(m.group(2))
    except json.JSONDecodeError:
        data = {}
    return {
        "card_id": f"card_{uuid.uuid4().hex[:8]}",
        "card_type": card_type,
        "data": data,
    }


def _extract_result(text: str) -> dict[str, Any] | None:
    """从 LLM 文本中提取最终结果标记。"""
    import re
    m = re.search(r'<!--RESULT-->\s*\n?(.*?)\n?\s*<!--ENDRESULT-->', text, re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def _strip_card_markers(text: str) -> str:
    import re
    return re.sub(r'<!--CARD:.*?-->.*?<!--ENDCARD-->', '', text, flags=re.DOTALL).strip()


def _strip_result_markers(text: str) -> str:
    import re
    return re.sub(r'<!--RESULT-->.*?<!--ENDRESULT-->', '', text, flags=re.DOTALL).strip()


def _is_tool_success(result_obj: dict[str, Any]) -> bool:
    """判断工具调用是否成功。

    多数 handler 返回 {"success": bool, ...}，优先采信它。
    没有该字段时，回退到「result 里有没有非空 error」——
    注意 success=True 的返回里常带 "error": None，必须判 None/空串，
    不能用简单的 ``"error" not in result_obj``，否则会把成功误判成失败。
    """
    if "success" in result_obj:
        return bool(result_obj["success"])
    err = result_obj.get("error")
    return not err  # None / "" / 0 / False 都视为无错误


def _is_fatal_llm_error(err: BaseException) -> bool:
    """判断 LLM 错误是否为「确定性」错误——重试必然失败，应立即放弃。

    主要识别 HTTP 4xx（排除 429）：这类错误源于请求本身违反 provider 协议
    （如 GLM 智谱不接受 role=tool 消息、reasoning_content 缺失、上下文超长等），
    不改历史/请求体就重试多少次都是同样的 400。

    429（限流）虽然也是 4xx，但它是临时性的——等待后重试通常能恢复，
    因此不算 fatal，应走正常的重试退避路径。

    5xx / 网络超时 / 连接重置等属于瞬时错误，仍可重试。
    """
    try:
        import httpx
    except ImportError:  # pragma: no cover - httpx 是硬依赖
        return False
    # httpx.HTTPStatusError 在 llm_client 里被包成「HTTP {code}: {body}」字符串再抛出，
    # 这里直接看异常消息里的状态码前缀更稳健（不依赖异常类型保留）。
    msg = str(err)
    code: int | None = None
    if isinstance(err, httpx.HTTPStatusError):
        code = err.response.status_code
    else:
        # 兜底：字符串里匹配 "HTTP 4xx:"
        if msg.startswith("HTTP 4") and ":" in msg:
            prefix = msg[5:8]  # 取 "4xx" 三位
            if prefix.isdigit():
                code = int(prefix)
    if code is None:
        return False
    # 4xx 但排除 429（限流可恢复）
    return 400 <= code < 500 and code != 429


def _is_rate_limited(err: BaseException) -> bool:
    """判断是否为 429 限流。"""
    try:
        import httpx
    except ImportError:  # pragma: no cover
        return False
    if isinstance(err, httpx.HTTPStatusError):
        return err.response.status_code == 429
    msg = str(err)
    return msg.startswith("HTTP 429")


def _retry_delay(err: BaseException, attempt: int) -> float:
    """计算重试退避时长（秒）。

    429 限流：指数退避（5s / 15s / 30s），给 provider 充分喘息时间；
    其它瞬时错误：线性退避（1s / 2s）。
    退避上限 30s，避免单次重试等太久。
    """
    if _is_rate_limited(err):
        return min(30.0, 5.0 * (2 ** (attempt - 1)))  # 5, 15, 30...
    return float(attempt)


def _tool_summary(name: str, args: dict[str, Any]) -> str:
    if name == "search_songs":
        return f"搜索「{args.get('keyword', '')}」"
    if name == "get_hot_songs":
        return "获取热门歌曲"
    if name == "download_song":
        return f"下载「{args.get('title', args.get('source_id', ''))}」"
    if name == "check_song_cache":
        return "查询本地缓存"
    if name == "check_clip_cache":
        return "查询已有片段"
    if name == "render_clip":
        return "合成视频片段"
    if name == "create_mix_project":
        return f"拼接长视频（{len(args.get('clip_ids', []))}个片段）"
    if name == "generate_publish_info":
        return "生成发布信息（标题/简介/标签）"
    if name == "generate_cover":
        return "生成封面图（横屏/竖屏/4:3）"
    if name == "publish_video":
        return f"发布到 {args.get('platform', 'bilibili')}"
    if name == "list_songs":
        return "列出曲库歌曲"
    if name == "list_wallpapers":
        return "列出可用壁纸"
    return name
