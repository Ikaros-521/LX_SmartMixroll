import { api } from './client';
import type { Page, Song, SongMeta } from '@/types';

export interface SongListParams {
  keyword?: string;
  source?: string;
  artist?: string;
  style?: string;
  theme?: string;
  status?: string;
  order_by?: string;
  desc?: boolean;
  page?: number;
  page_size?: number;
}

export const songsApi = {
  list: (params: SongListParams = {}) =>
    api.get<Page<Song>>('/songs', { params }).then((r) => r.data),

  get: (id: string) => api.get<Song>(`/songs/${id}`).then((r) => r.data),

  update: (id: string, data: Partial<Song>) =>
    api.patch<Song>(`/songs/${id}`, data).then((r) => r.data),

  remove: (id: string) => api.delete(`/songs/${id}`).then((r) => r.data),

  removeBatch: (ids: string[]) =>
    api.post<{ message: string }>('/songs/batch-delete', { ids }).then((r) => r.data),

  search: (keyword: string, source = 'netease', limit = 20) =>
    api
      .post<{ job_id: string; ok: boolean }>('/songs/search', {
        keyword,
        source,
        limit,
      })
      .then((r) => r.data),

  searchPreview: (keyword: string, source = 'netease', limit = 20) =>
    api
      .post<{ songs: SongMeta[]; total: number }>('/songs/search-preview', {
        keyword,
        source,
        limit,
      })
      .then((r) => r.data),

  downloadBatch: (songs: SongMeta[]) =>
    api
      .post<{ job_id: string; ok: boolean }>('/songs/download-batch', { songs })
      .then((r) => r.data),

  importLocal: (data: {
    file_path: string;
    title?: string;
    artist?: string;
    album?: string;
    style?: string;
    theme?: string;
    lrc_path?: string;
    copy?: boolean;
  }) => api.post<Song>('/songs/import-local', data).then((r) => r.data),

  audioUrl: (id: string) => `/api/v1/songs/${id}/audio`,

  // 网易云登录
  neteaseLogin: (data: { phone?: string; password?: string; cookie?: string }) =>
    api
      .post<{ ok: boolean; nickname?: string; error?: string }>('/songs/netease/login', data)
      .then((r) => r.data),

  neteaseStatus: () =>
    api
      .get<{ logged_in: boolean; info: { nickname: string; vipType: number } | null }>(
        '/songs/netease/status'
      )
      .then((r) => r.data),

  neteaseLogout: () =>
    api.post<{ ok: boolean }>('/songs/netease/logout').then((r) => r.data),

  previewUrl: (source: string, sourceId: string) =>
    api
      .get<{ url: string }>('/songs/preview-url', { params: { source, source_id: sourceId } })
      .then((r) => r.data),
};
