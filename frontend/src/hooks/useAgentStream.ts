// SSE hook：连接 Agent 会话流，处理所有事件类型
import { useRef, useCallback, useEffect } from 'react';
import type { AgentEvent, AgentEventType } from '@/types';

export type EventHandler = (event: AgentEvent) => void;

interface UseAgentStreamResult {
  connect: (sessionId: string) => void;
  disconnect: () => void;
  isConnected: boolean;
}

export function useAgentStream(onEvent: EventHandler): UseAgentStreamResult {
  const esRef = useRef<EventSource | null>(null);
  const connectedRef = useRef(false);

  const disconnect = useCallback(() => {
    if (esRef.current) {
      esRef.current.close();
      esRef.current = null;
    }
    connectedRef.current = false;
  }, []);

  const connect = useCallback(
    (sessionId: string) => {
      disconnect();
      const url = `/api/v1/agent/sessions/${sessionId}/stream`;
      const es = new EventSource(url);
      esRef.current = es;

      es.onopen = () => {
        connectedRef.current = true;
      };

      es.onerror = () => {
        connectedRef.current = false;
      };

      // 注册所有事件类型
      const eventTypes: AgentEventType[] = [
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

      eventTypes.forEach((et) => {
        es.addEventListener(et, (e: MessageEvent) => {
          try {
            const data = JSON.parse(e.data) as AgentEvent;
            data.type = et;
            onEvent(data);
          } catch {
            /* ignore parse errors */
          }
        });
      });

      // 兜底：onmessage 处理未命名事件
      es.onmessage = (e: MessageEvent) => {
        try {
          const data = JSON.parse(e.data) as AgentEvent;
          if (data.type) {
            onEvent(data);
          }
        } catch {
          /* ignore */
        }
      };
    },
    [disconnect, onEvent]
  );

  useEffect(() => {
    return () => disconnect();
  }, [disconnect]);

  return {
    connect,
    disconnect,
    isConnected: connectedRef.current,
  };
}
