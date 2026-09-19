import { api } from './client';
import type { MixProject, MixRule, Page } from '@/types';

export interface MixListParams {
  status?: string;
  page?: number;
  page_size?: number;
}

export interface PreviewItem {
  order: number;
  clip_id: string;
  song_id: string;
  title: string;
  artist: string | null;
  ratio: string;
  duration: number | null;
  transition: string;
}

export interface PreviewResult {
  items: PreviewItem[];
  count: number;
  total_duration: number;
  transition?: string;
  transition_duration?: number;
}

export const mixApi = {
  list: (params: MixListParams = {}) =>
    api.get<Page<MixProject>>('/mix', { params }).then((r) => r.data),

  get: (id: string) =>
    api.get<MixProject>(`/mix/${id}`).then((r) => r.data),

  create: (data: { name: string; ratio: '16:9' | '9:16'; rule: MixRule }) =>
    api.post<MixProject>('/mix', data).then((r) => r.data),

  update: (id: string, data: { name?: string; rule?: Partial<MixRule> }) =>
    api.patch<MixProject>(`/mix/${id}`, data).then((r) => r.data),

  remove: (id: string) => api.delete(`/mix/${id}`).then((r) => r.data),

  render: (id: string) =>
    api
      .post<{ job_id: string; ok: boolean }>(`/mix/${id}/render`)
      .then((r) => r.data),

  /** 预览已存在项目的选片 */
  previewProject: (id: string) =>
    api.post<PreviewResult>(`/mix/${id}/preview`).then((r) => r.data),

  /** 按规则 dry-run 预览（无需先创建项目） */
  previewRule: (rule: Partial<MixRule>) =>
    api.post<PreviewResult>('/mix/preview', rule).then((r) => r.data),

  /** 按规则 dry-run 选片后让 LLM 生成项目名 */
  suggestName: (rule: Partial<MixRule>) =>
    api
      .post<{ name: string; count: number; warning?: string }>('/mix/suggest-name', rule)
      .then((r) => r.data),

  /** AI 自动混排：按数量/需求描述让 LLM 选歌建项目（后台任务，进度走 SSE） */
  autoCreate: (data: {
    count: number;
    prompt?: string;
    ratio: '16:9' | '9:16';
    transition?: string;
    transition_duration?: number;
    auto_render?: boolean;
  }) =>
    api
      .post<{ job_id: string; ok: boolean }>('/mix/auto-create', data)
      .then((r) => r.data),

  reorder: (id: string, items: { item_id: string; order?: number; transition?: string }[]) =>
    api.patch(`/mix/${id}/items`, items).then((r) => r.data),
};
