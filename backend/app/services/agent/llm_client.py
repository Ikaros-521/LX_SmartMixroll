"""LLM API 调用封装。

支持 OpenAI 兼容接口（OpenAI / 智谱 / DeepSeek 等）。
用于 Agent 编排中的规划、工具选择、元数据生成等。
"""
from __future__ import annotations

import json
from typing import Any, AsyncIterator, Optional

import httpx

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# 默认的 Agent LLM 配置（独立于高潮检测用的 LLM 配置）
DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_BASE_URL = "https://api.openai.com/v1"


class LLMClient:
    """轻量 LLM 调用客户端。

    优先使用 Agent 专用配置，未设置时回退到通用 LLM 配置。
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ) -> None:
        # 优先用 Agent 专用配置（AGENT_LLM_*），未设置时回退到通用 LLM_* 配置
        self.api_key = (
            api_key
            or getattr(settings, "AGENT_LLM_API_KEY", None)
            or settings.LLM_API_KEY
            or ""
        )
        self.base_url = (
            base_url
            or getattr(settings, "AGENT_LLM_BASE_URL", None)
            or settings.LLM_BASE_URL
            or DEFAULT_BASE_URL
        ).rstrip("/")
        self.model = (
            model
            or getattr(settings, "AGENT_LLM_MODEL", None)
            or settings.LLM_MODEL
            or DEFAULT_MODEL
        )

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        timeout: float = 60.0,
    ) -> dict[str, Any]:
        """发送 Chat Completion 请求。

        Returns:
            {
                "role": "assistant",
                "content": "..." | None,
                "tool_calls": [...] | None,
                "finish_reason": "stop" | "tool_calls" | ...
            }
        """
        if not self.available:
            raise RuntimeError("LLM API Key 未配置（需设置 AGENT_LLM_API_KEY 或 LLM_API_KEY）")

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "model": self.model,
            "messages": _adapt_messages_for_provider(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()

        choice = data["choices"][0]
        msg = choice["message"]
        result: dict[str, Any] = {
            "role": msg.get("role", "assistant"),
            "content": msg.get("content"),
            "tool_calls": msg.get("tool_calls"),
            "finish_reason": choice.get("finish_reason", "stop"),
        }
        logger.debug("LLM chat: finish_reason=%s content_len=%d tool_calls=%d",
                     result["finish_reason"],
                     len(result["content"] or ""),
                     len(result["tool_calls"] or []))
        return result

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        timeout: float = 120.0,
    ) -> AsyncIterator[dict[str, Any]]:
        """流式 Chat Completion，逐 chunk yield。

        每个 chunk 是部分 delta：
          {"type": "text", "content": "好"}          — 文本片段
          {"type": "tool_call", "index": 0, "delta": {...}}  — 工具调用的增量
          {"type": "done", "finish_reason": "stop"}   — 结束

        调用方根据 type 拼接成最终内容。
        """
        if not self.available:
            raise RuntimeError("LLM API Key 未配置")

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "model": self.model,
            "messages": _adapt_messages_for_provider(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": False},
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"

        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream("POST", url, headers=headers, json=body) as resp:
                if resp.status_code >= 400:
                    # 读取错误响应体再抛出，避免 httpx 的 raise_for_status
                    # 丢掉 API 返回的具体错误信息（如 reasoning_content 缺失）
                    err_body = await resp.aread()
                    raise httpx.HTTPStatusError(
                        f"HTTP {resp.status_code}: {err_body.decode('utf-8', 'ignore')[:500]}",
                        request=resp.request,
                        response=resp,
                    )
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data: "):
                        continue
                    data_str = line[6:]
                    if data_str.strip() == "[DONE]":
                        yield {"type": "done", "finish_reason": "stop"}
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    choice = chunk.get("choices", [{}])[0]
                    delta = choice.get("delta", {})
                    finish = choice.get("finish_reason")

                    # 思维链 delta（DeepSeek / GLM 等推理模型）
                    # 必须在下一轮请求里回传，否则带 tool_calls 时会 400
                    if "reasoning_content" in delta and delta["reasoning_content"]:
                        yield {
                            "type": "reasoning",
                            "content": delta["reasoning_content"],
                        }

                    # 文本 delta
                    if "content" in delta and delta["content"]:
                        yield {"type": "text", "content": delta["content"]}

                    # 工具调用 delta
                    if "tool_calls" in delta:
                        for tc in delta["tool_calls"]:
                            yield {
                                "type": "tool_call",
                                "index": tc.get("index", 0),
                                "id": tc.get("id"),
                                "name": tc.get("function", {}).get("name"),
                                "arguments": tc.get("function", {}).get("arguments", ""),
                            }

                    if finish:
                        yield {"type": "done", "finish_reason": finish}
                        break

    async def chat_simple(
        self,
        system_prompt: str,
        user_message: str,
        *,
        temperature: float = 0.7,
        max_tokens: int = 4096,
    ) -> str:
        """发送简单对话，返回纯文本。"""
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ]
        result = await self.chat(messages, temperature=temperature, max_tokens=max_tokens)
        return result.get("content") or ""

    async def chat_with_tools(
        self,
        system_prompt: str,
        user_message: str,
        tools: list[dict[str, Any]],
        *,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> dict[str, Any]:
        """发送带工具定义的对话。"""
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ]
        return await self.chat(messages, tools=tools, temperature=temperature, max_tokens=max_tokens)


def _adapt_messages_for_provider(
    messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """把消息历史适配为目标 provider 能接受的形态。

    背景：部分自建/代理型 OpenAI 兼容服务（如 Rust 实现的网关）的 messages
    role 枚举只覆盖 user/assistant/system，收到 OpenAI 标准的 role=tool 消息会
    反序列化失败并返回 400：
        "unknown variant `tool`, expected one of `user`, `assistant`, `system`"
    而 assistant 携带 tool_calls 这类结构，这些 provider 通常能正常处理。

    策略：把 role=tool 的工具结果消息转成 role=user，并把 tool_call_id 与
    工具名/结果放进 content（结构化 JSON 文本），让模型在 user 消息里看到工具
    执行结果。原 tool_call_id 不再以顶层字段下发（避免触发未知字段校验）。

    这是对 tool-calling 协议不完整支持的兜底；官方 OpenAI / 智谱官方 / DeepSeek
    等支持 role=tool 的 provider 上，转换后内容语义等价，不影响多轮工具调用。
    """
    out: list[dict[str, Any]] = []
    for msg in messages:
        if msg.get("role") != "tool":
            out.append(msg)
            continue
        content = msg.get("content")
        payload: dict[str, Any] = {"result": content}
        if msg.get("tool_call_id"):
            payload["tool_call_id"] = msg["tool_call_id"]
        if msg.get("name"):
            payload["name"] = msg["name"]
        out.append({
            "role": "user",
            "content": json.dumps(payload, ensure_ascii=False),
        })
    return out


def get_llm_client(
    api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
) -> LLMClient:
    """获取 LLM 客户端实例（每次新建，无状态）。"""
    return LLMClient(api_key=api_key, base_url=base_url, model=model)
