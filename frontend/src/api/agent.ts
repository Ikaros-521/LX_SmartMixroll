// Agent 编排 API（会话式）
import { api } from './client';
import type { AgentSession, AgentMessage, VideoProgram, Page } from '@/types';

export const agentApi = {
  // ── Session ──
  create: (data: { goal: string; ratio?: string; mode?: string }): Promise<{ session: AgentSession; ok: boolean }> =>
    api.post('/agent/sessions', data).then((r) => r.data),

  list: (params?: Record<string, unknown>): Promise<Page<AgentSession>> =>
    api.get('/agent/sessions', { params }).then((r) => r.data),

  get: (id: string): Promise<AgentSession> =>
    api.get(`/agent/sessions/${id}`).then((r) => r.data),

  remove: (id: string): Promise<void> =>
    api.delete(`/agent/sessions/${id}`).then((r) => r.data),

  // ── Messages ──
  listMessages: (sessionId: string): Promise<{ items: AgentMessage[] }> =>
    api.get(`/agent/sessions/${sessionId}/messages`).then((r) => r.data),

  sendMessage: (sessionId: string, content: string): Promise<{ ok: boolean; message: AgentMessage }> =>
    api.post(`/agent/sessions/${sessionId}/messages`, { content }).then((r) => r.data),

  // ── Cards ──
  respondCard: (
    sessionId: string,
    cardId: string,
    response: { action: string; selected?: string[]; edits?: Record<string, unknown> }
  ): Promise<{ ok: boolean }> =>
    api.post(`/agent/sessions/${sessionId}/cards/${cardId}`, response).then((r) => r.data),

  // ── Cancel ──
  cancel: (sessionId: string): Promise<{ ok: boolean }> =>
    api.post(`/agent/sessions/${sessionId}/cancel`).then((r) => r.data),

  // ── Stream ──
  streamUrl: (sessionId: string): string =>
    `/api/v1/agent/sessions/${sessionId}/stream`,

  // ── Programs ──
  listPrograms: (params?: Record<string, unknown>): Promise<Page<VideoProgram>> =>
    api.get('/agent/programs', { params }).then((r) => r.data),

  getProgram: (id: string): Promise<VideoProgram> =>
    api.get(`/agent/programs/${id}`).then((r) => r.data),

  deleteProgram: (id: string): Promise<void> =>
    api.delete(`/agent/programs/${id}`).then((r) => r.data),
};
