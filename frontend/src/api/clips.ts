import { api } from './client';
import type { Clip, Page } from '@/types';

export interface ClipListParams {
  song_id?: string;
  ratio?: string;
  status?: string;
  page?: number;
  page_size?: number;
}

export const clipsApi = {
  list: (params: ClipListParams = {}) =>
    api.get<Page<Clip>>('/clips', { params }).then((r) => r.data),

  get: (id: string) => api.get<Clip>(`/clips/${id}`).then((r) => r.data),

  remove: (id: string) => api.delete(`/clips/${id}`).then((r) => r.data),

  render: (data: {
    song_id: string;
    wallpaper_id?: string;
    template_id?: string;
    ratio: '16:9' | '9:16';
    mode: 'full' | 'high_chorus';
  }) =>
    api
      .post<{ job_id: string; clip_id: string; ok: boolean }>('/clips/render', data)
      .then((r) => r.data),
};
