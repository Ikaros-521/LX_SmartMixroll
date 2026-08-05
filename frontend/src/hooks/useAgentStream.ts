// 全局 Agent SSE 订阅 hook。
//
// 关键设计（参照 useJobStream）：EventSource 是模块级单例，全局在 App.tsx
// 挂载一次，靠 refCount 维持生命周期。这样切换页面（AgentPage unmount）时
// 不会断流——后端 orchestrator 继续跑，事件持续写入 agentStreamStore，
// 切回来仍能看到全部进度。
//
// 与 useJobStream 的区别：agent 是「按会话」单连接（同一时刻只订阅一个
// 会话），所以单例里记录 currentSessionId，connect(newId) 时切换会话。
import { useEffect } from 'react';
import type { AgentEvent, AgentEventType } from '@/types';
import { useAgentStreamStore } from '@/stores/agentStreamStore';

// ── 模块级单例 ──
let es: EventSource | null = null;
let refCount = 0;
let subscribedSessionId: string | null = null;

const EVENT_TYPES: AgentEventType[] = [
  'thinking',
  'thinking_start',
  'thinking_done',
  'tool_start',
  'tool_end',
  'card',
  'message',
  'done',
  'error',
  'cancelled',
  'status',
];

/** 实际建立/切换到指定会话的 SSE 连接（幂等：同会话不重连）。 */
function attach(sessionId: string, applyEvent: (e: AgentEvent) => void, setConnected: (v: boolean) => void) {
  if (es && subscribedSessionId === sessionId) return; // 已订阅同一会话
  // 切换会话：先关旧连接
  if (es) {
    es.close();
    es = null;
  }
  subscribedSessionId = sessionId;
  const url = `/api/v1/agent/sessions/${sessionId}/stream`;
  const stream = new EventSource(url);
  es = stream;

  stream.onopen = () => setConnected(true);
  stream.onerror = () => setConnected(false);

  EVENT_TYPES.forEach((et) => {
    stream.addEventListener(et, (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data) as AgentEvent;
        data.type = et;
        applyEvent(data);
      } catch {
        /* ignore parse errors */
      }
    });
  });

  // 兜底：未命名事件
  stream.onmessage = (e: MessageEvent) => {
    try {
      const data = JSON.parse(e.data) as AgentEvent;
      if (data.type) applyEvent(data);
    } catch {
      /* ignore */
    }
  };
}

function detach(setConnected: (v: boolean) => void) {
  if (es) {
    es.close();
    es = null;
  }
  subscribedSessionId = null;
  setConnected(false);
}

interface UseAgentStreamResult {
  /** 订阅指定会话的事件流（幂等：同会话不重连）。 */
  connect: (sessionId: string) => void;
  /** 主动断开当前会话的事件流。 */
  disconnect: () => void;
}

/**
 * 全局 Agent SSE hook。在 App.tsx 根组件挂载一次即可（与 useJobStream 同级）。
 * 事件统一写入 agentStreamStore，所有页面共享同一份状态。
 */
export function useAgentStream(): UseAgentStreamResult {
  const applyEvent = useAgentStreamStore((s) => s.applyEvent);
  const setConnected = useAgentStreamStore((s) => s.setConnected);

  useEffect(() => {
    refCount += 1;
    return () => {
      refCount -= 1;
      // 没有任何挂载点时才真正关闭连接（全局常驻场景下永不为 0）
      if (refCount <= 0) {
        detach(setConnected);
        refCount = 0;
      }
    };
  }, [setConnected]);

  const connect = (sessionId: string) => {
    attach(sessionId, applyEvent, setConnected);
  };

  const disconnect = () => {
    detach(setConnected);
  };

  return { connect, disconnect };
}
