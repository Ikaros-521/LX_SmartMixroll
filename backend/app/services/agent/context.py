"""Agent 对话历史的上下文压缩。

在发送给 LLM 之前对历史做压缩，避免长对话 token 爆炸导致 provider 拒绝
（429 / 上下文超长）。压缩只作用于「发给 LLM 的副本」，不修改 orchestrator
持有的 _messages 本体——完整历史仍原样落库，是事实来源。

两阶段压缩：
  阶段一（纯本地，零成本）：折叠较早的 tool role 消息的大 JSON 返回，
    把 {"songs":[...10首...]} 压成一行 "命中 10 首" 之类。
  阶段二（调 LLM 摘要）：阶段一后仍超阈值时，把较早的 user/assistant
    文本打包让 LLM 总结成一条 system 摘要消息，替换掉那段历史。
    摘要失败则降级为只用阶段一的结果。

协议安全：压缩不会破坏 tool_calls / tool 响应的配对——折叠只改 tool 消息的
content（仍是一条 role=tool 消息，tool_call_id 不变），保留区原样不动。
"""
from __future__ import annotations

import json
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

# token 粗估系数：中文为主的历史，约 2.5 字符/token（保守）
_CHARS_PER_TOKEN = 2.5
# 每条消息的固定开销（role 标签、分隔等），粗略 ~4 token
_MSG_OVERHEAD = 4


def estimate_tokens(messages: list[dict[str, Any]]) -> int:
    """粗略估算消息列表的 token 数。

    用字符数 / 2.5 作主体估算（中文为主的对话，保守值），每条消息再加 ~4 token
    固定开销。不追求精确（流式响应拿不到 usage），只要量级正确能触发压缩即可。
    """
    total_chars = 0
    for m in messages:
        # content
        c = m.get("content")
        if isinstance(c, str):
            total_chars += len(c)
        # reasoning_content（推理模型思维链，可能很长）
        rc = m.get("reasoning_content")
        if isinstance(rc, str):
            total_chars += len(rc)
        # tool_calls 的 arguments
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function") or {}
            total_chars += len(fn.get("arguments") or "")
            total_chars += len(fn.get("name") or "")
    return int(total_chars / _CHARS_PER_TOKEN) + len(messages) * _MSG_OVERHEAD


def fold_tool_content(content: str, max_len: int = 20) -> str:
    """把 tool 返回的大 JSON 折叠成一行简短摘要。

    解析成功则按结构提取关键信息（命中数 / success / error），失败或本身就很短
    则原样返回。例：
      {"songs":[...10首...]}      → "返回 10 项"
      {"success":true,"clip_id":..} → "成功"
      {"error":"xxx"}               → "失败: xxx"
    """
    if not content or len(content) <= max_len:
        return content
    try:
        obj = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        # 非 JSON 或解析失败：截断到 max_len
        return content[:max_len] + "…"

    if not isinstance(obj, dict):
        return content[:max_len] + "…"

    parts: list[str] = []
    # 命中数量类：songs / clips / wallpapers / program 等数组字段
    for key in ("songs", "clips", "wallpapers", "items", "results"):
        v = obj.get(key)
        if isinstance(v, list):
            parts.append(f"返回 {len(v)} 项")
            break
    # total 字段
    if "total" in obj and isinstance(obj["total"], int):
        parts.append(f"共 {obj['total']}")

    # 成功 / 失败
    if obj.get("success") is True:
        parts.append("成功")
    elif obj.get("success") is False:
        parts.append("失败")
    err = obj.get("error")
    if isinstance(err, str) and err:
        parts.append(f"错误: {err[:40]}")

    if not parts:
        # 没有可提取的结构化信息，截断原始内容
        return content[:max_len] + "…"
    return "，".join(parts)


def compact_messages(
    messages: list[dict[str, Any]],
    max_tokens: int,
    keep_recent: int,
    tool_fold_chars: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """压缩消息列表，返回 (压缩后副本, 需要被摘要的早期消息段)。

    - messages: 待发送的完整历史（已过 _sanitize_messages_for_llm 清洗）
    - 返回的新列表是深拷贝，不修改入参
    - 第二个返回值：阶段一折叠后仍超阈值时，被替换掉的早期 user/assistant
      消息段（供阶段二 LLM 摘要用）；未触发阶段二时为空列表

    压缩规则：
      - 第 0 条（system prompt）永远原样保留
      - 末尾 keep_recent 条原样保留（含正在进行的 tool_calls 配对）
      - 中间的 tool role 消息：content 折叠为一行摘要
      - 中间的 user/assistant 文本：阶段二触发时被收集走做摘要，副本里用
        一条 system 摘要占位；未触发阶段二则原样保留
    """
    if not messages:
        return list(messages), []

    # 先做阶段一：折叠中间区段的 tool 返回
    folded = _fold_middle_tools(messages, keep_recent, tool_fold_chars)

    if estimate_tokens(folded) <= max_tokens:
        # 阶段一就够了，不需要 LLM 摘要
        return folded, []

    # 阶段一仍超阈值 → 收集早期 user/assistant 文本供摘要
    early = _collect_early_text(folded, keep_recent)
    if not early:
        # 没有可摘要的文本（可能历史主要是 tool 消息），无法进一步压缩
        return folded, []

    logger.info(
        "上下文压缩：阶段一折叠后仍超阈值（%d tokens），触发 LLM 摘要 %d 条早期消息",
        estimate_tokens(folded), len(early),
    )
    return folded, early


def _fold_middle_tools(
    messages: list[dict[str, Any]],
    keep_recent: int,
    tool_fold_chars: int,
) -> list[dict[str, Any]]:
    """折叠中间区段（非首条 system、非末尾 keep_recent 条）的 tool 消息 content。"""
    n = len(messages)
    # 保护首条（system prompt）和末尾 keep_recent 条不动
    first_protected = 1  # 首条 system
    last_protected_start = max(first_protected, n - keep_recent)

    result: list[dict[str, Any]] = []
    for i, m in enumerate(messages):
        if i < first_protected or i >= last_protected_start:
            # 保护区：原样拷贝
            result.append(dict(m))
            continue
        # 中间区：tool 消息折叠 content
        if m.get("role") == "tool":
            new_m = dict(m)
            c = m.get("content")
            if isinstance(c, str):
                new_m["content"] = fold_tool_content(c, tool_fold_chars)
            result.append(new_m)
        else:
            result.append(dict(m))
    return result


def _collect_early_text(
    messages: list[dict[str, Any]],
    keep_recent: int,
) -> list[dict[str, Any]]:
    """收集中间区段的 user/assistant（纯文本）消息，供阶段二摘要。

    不收集：system、tool、带 tool_calls 的 assistant（这些摘要意义不大且
    会破坏协议配对）。
    """
    n = len(messages)
    first_protected = 1
    last_protected_start = max(first_protected, n - keep_recent)

    early: list[dict[str, Any]] = []
    for i, m in enumerate(messages):
        if i < first_protected or i >= last_protected_start:
            continue
        role = m.get("role")
        if role in ("user", "assistant") and not m.get("tool_calls"):
            c = m.get("content")
            if isinstance(c, str) and c.strip():
                early.append(dict(m))
    return early


def build_summary_message(summary: str) -> dict[str, Any]:
    """把 LLM 生成的摘要包装成一条 system 消息。"""
    return {
        "role": "system",
        "content": f"[较早对话的摘要]\n{summary}",
    }


def replace_early_with_summary(
    messages: list[dict[str, Any]],
    keep_recent: int,
    summary: str,
) -> list[dict[str, Any]]:
    """用摘要消息替换掉中间区段里被摘要过的 user/assistant 文本消息。

    保留：首条 system、末尾 keep_recent 条、所有 tool 消息和带 tool_calls 的
    assistant（维持协议配对）。被替换的早期文本消息合并成一条 system 摘要。
    """
    n = len(messages)
    first_protected = 1
    last_protected_start = max(first_protected, n - keep_recent)

    result: list[dict[str, Any]] = []
    summary_inserted = False
    for i, m in enumerate(messages):
        if i < first_protected or i >= last_protected_start:
            result.append(dict(m))
            continue
        role = m.get("role")
        # tool 消息和带 tool_calls 的 assistant 必须保留（协议配对）
        if role == "tool" or m.get("tool_calls"):
            result.append(dict(m))
            continue
        # user / 纯文本 assistant：用摘要替换（只插一次）
        if not summary_inserted:
            result.append(build_summary_message(summary))
            summary_inserted = True
        # 否则丢弃该条（已被摘要覆盖）

    if not summary_inserted:
        # 没有可替换的（理论上不会到这里，阶段二触发前已检查）
        result.append(build_summary_message(summary))
    return result
