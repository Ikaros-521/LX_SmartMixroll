import { api } from './client';
import type { MixProject, MixRule, Page } from '@/types';

export interface MixListParams {
  status?: string;
  page?: number;
  page_size?: number;
}

export const mixApi = {
  list: (params: MixListParams = {}) =>
    api.get<Page<MixProject>>('/mix', { params }).then((r) => r.data),

  get: (id: string) =>
    api.get<MixProject>(`/mix/${id}`).then((r) => r.data),

  create: (data: { name: string; ratio: '16:9' | '9:16'; rule: MixRule }) =>
    api.post<MixProject>('/mix', data).then((r) => r.data),

  remove: (id: string) => api.delete(`/mix/${id}`).then((r) => r.data),

  render: (id: string) =>
    api
      .post<{ job_id: string; ok: boolean }>(`/mix/${id}/render`)
      .then((r) => r.data),

  reorder: (id: string, items: { item_id: string; order?: number; transition?: string }[]) =>
    api.patch(`/mix/${id}/items`, items).then((r) => r.data),
};
