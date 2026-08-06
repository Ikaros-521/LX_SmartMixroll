// Agent 会话流的跨页面状态载体。
//
// 为什么要这个 store：原实现把 currentId/messages/isRunning 等全部放在
// AgentPage 的 useState 里，而 AgentPage 是路由级组件——切到别的页面就
// unmount，状态丢失，useAgentStream 的 cleanup 还会关掉 EventSource，
// 导致「切页就断流」。把状态上提到全局 zustand store 后，组件 unmount
// 不再丢状态，配合全局单例 SSE（见 useAgentStream）即可跨页面存活。
import { create } from 'zustand';
import type { AgentEvent } from '@/types';

// ── 显示消息（统一前端展示）──
export interface DisplayMessage {
  id: string;
  role: 'user' | 'assistant' | 'tool' | 'system' | 'card';
  content?: string;
  // tool
  toolName?: string;
  toolSummary?: string;
  toolSuccess?: boolean;
  // card
  cardId?: string;
  cardType?: string;
  cardData?: Record<string, unknown>;
  cardResponded?: boolean;
  // streaming text
  isStreaming?: boolean;
  // error
  isError?: boolean;
}

interface AgentStreamState {
  // 当前选中的会话 id
  currentSessionId: string | null;
  // 当前会话的消息列表
  messages: DisplayMessage[];
  // 是否正在执行（流式回复中 / 工具运行中）
  isRunning: boolean;
  // 是否等待卡片响应
  isWaitingCard: boolean;
  // 当前等待响应的卡片 id
  currentCardId: string | null;
  // SSE 是否已连接
  connected: boolean;

  // ── actions ──
  setCurrentSession: (sid: string | null) => void;
  setMessages: (msgs: DisplayMessage[]) => void;
  appendMessage: (msg: DisplayMessage) => void;
  // 把一条 SSE 事件规约到状态（reducer 风格）
  applyEvent: (event: AgentEvent) => void;
  // 用户/卡片操作
  setRunning: (v: boolean) => void;
  setWaitingCard: (v: boolean, cardId?: string | null) => void;
  markCardResponded: (cardId: string) => void;
  resetRuntime: () => void;
  clear: () => void;
  setConnected: (v: boolean) => void;
}

export const useAgentStreamStore = create<AgentStreamState>((set) => ({
  currentSessionId: null,
  messages: [],
  isRunning: false,
  isWaitingCard: false,
  currentCardId: null,
  connected: false,

  setCurrentSession: (sid) =>
    set({ currentSessionId: sid }),

  setMessages: (msgs) => set({ messages: msgs }),

  appendMessage: (msg) =>
    set((s) => ({ messages: [...s.messages, msg] })),

  applyEvent: (event) =>
    set((s) => {
      const now = Date.now().toString();
      switch (event.type) {
        case 'thinking_start': {
          const last = s.messages[s.messages.length - 1];
          if (last && last.isStreaming) return s;
          return {
            messages: [...s.messages, {
              id: `think-${now}`, role: 'assistant', content: '', isStreaming: true,
            }],
          };
        }
        case 'thinking': {
          const idx = s.messages.length - 1;
          if (idx < 0 || !s.messages[idx].isStreaming) return s;
          const updated = [...s.messages];
          updated[idx] = {
            ...updated[idx],
            content: (updated[idx].content || '') + (event.text || ''),
          };
          return { messages: updated };
        }
        case 'thinking_done': {
          const idx = s.messages.length - 1;
          if (idx < 0 || !s.messages[idx].isStreaming) return s;
          const updated = [...s.messages];
          updated[idx] = { ...updated[idx], isStreaming: false };
          return { messages: updated };
        }
        case 'message': {
          // 去重：纯文本回复在后端已通过 thinking_start/thinking/thinking_done
          // 流式渲染过（store 里已存在一条内容相同的 assistant 消息）。
          // 这里若再追加，会导致同一回复在界面上显示两遍。
          // 仅当「最后一条 assistant 消息内容与本次 text 不一致」时才追加。
          const text = event.text || '';
          const last = s.messages[s.messages.length - 1];
          if (last && last.role === 'assistant' && (last.content || '') === text && text) {
            return s; // 已由流式 thinking 渲染，跳过
          }
          return {
            messages: [...s.messages, {
              id: `msg-${now}`, role: 'assistant', content: text,
            }],
          };
        }
        case 'tool_start': {
          return {
            messages: [...s.messages, {
              id: `tool-${now}`,
              role: 'tool',
              toolName: event.tool,
              toolSummary: event.summary,
              toolSuccess: undefined,
            }],
          };
        }
        case 'tool_end': {
          const updated = [...s.messages];
          for (let i = updated.length - 1; i >= 0; i--) {
            if (
              updated[i].role === 'tool' &&
              updated[i].toolName === event.tool &&
              updated[i].toolSuccess === undefined
            ) {
              updated[i] = { ...updated[i], toolSuccess: event.success };
              break;
            }
          }
          return { messages: updated };
        }
        case 'card': {
          return {
            messages: [...s.messages, {
              id: `card-${event.card_id || now}`,
              role: 'card',
              cardId: event.card_id,
              cardType: event.card_type,
              cardData: event.data,
            }],
            currentCardId: event.card_id || null,
            isWaitingCard: true,
          };
        }
        case 'status': {
          if (event.status === 'waiting_card') return { isWaitingCard: true };
          return s;
        }
        case 'done': {
          // 有结构化成果时渲染为成果卡片（result 类型），否则回退到文本提示。
          // 历史消息里这条卡片由后端持久化（card_type='result'），
          // 刷新/切回会话时仍可恢复展示。
          const extra: DisplayMessage[] = event.program
            ? [{
                id: `result-${now}`,
                role: 'card' as const,
                cardType: 'result',
                cardData: event.program as unknown as Record<string, unknown>,
              }]
            : [{
                id: `done-${now}`,
                role: 'system' as const,
                content: '✅ 已完成',
              }];
          return {
            isRunning: false,
            isWaitingCard: false,
            messages: [...s.messages, ...extra],
          };
        }
        case 'error': {
          return {
            isRunning: false,
            isWaitingCard: false,
            messages: [...s.messages, {
              id: `err-${now}`, role: 'system',
              content: `❌ ${event.error || '未知错误'}`, isError: true,
            }],
          };
        }
        case 'cancelled': {
          return {
            isRunning: false,
            isWaitingCard: false,
            messages: [...s.messages, {
              id: `cancel-${now}`, role: 'system', content: '⏹ 已取消',
            }],
          };
        }
        default:
          return s;
      }
    }),

  setRunning: (v) => set({ isRunning: v }),

  setWaitingCard: (v, cardId = null) =>
    set({ isWaitingCard: v, currentCardId: cardId }),

  markCardResponded: (cardId) =>
    set((s) => ({
      messages: s.messages.map((m) =>
        m.cardId === cardId ? { ...m, cardResponded: true } : m
      ),
    })),

  resetRuntime: () =>
    set({ messages: [], isRunning: false, isWaitingCard: false, currentCardId: null }),

  clear: () =>
    set({
      currentSessionId: null,
      messages: [],
      isRunning: false,
      isWaitingCard: false,
      currentCardId: null,
    }),

  setConnected: (v) => set({ connected: v }),
}));
