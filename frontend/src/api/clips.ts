import { api } from './client';
import type { Clip, Page } from '@/types';

export interface ClipListParams {
  keyword?: string;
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

  removeBatch: (ids: string[]) =>
    api.post<{ message: string }>('/clips/batch-delete', { ids }).then((r) => r.data),

  render: (data: {
    song_id: string;
    wallpaper_id?: string;
    template_id?: string;
    ratio: '16:9' | '9:16';
    mode: 'full' | 'high_chorus';
  }) =>
    api
      .post<{
        job_id: string | null;
        clip_id: string;
        ok: boolean;
        action?: 'created_new' | 'replaced' | 'reused_ready' | 'reused_busy';
        message?: string;
      }>('/clips/render', data)
      .then((r) => r.data),

  renderBatch: (data: {
    song_ids: string[];
    ratio: '16:9' | '9:16';
    mode: 'full' | 'high_chorus';
    skip_existing?: boolean;
    template_id?: string;
  }) =>
    api
      .post<{
        created: { song_id: string; clip_id: string; job_id: string }[];
        skipped: { song_id: string; reason: string; clip_id?: string }[];
        job_ids: string[];
        total: number;
        ok: boolean;
      }>('/clips/render-batch', data)
      .then((r) => r.data),

  /** 批量上传本地视频导入为片段（拖拽用）。 */
  importUpload: (files: File[], artist?: string, onProgress?: (percent: number) => void) => {
    const form = new FormData();
    files.forEach((f) => form.append('files', f));
    if (artist) form.append('artist', artist);
    return api
      .post<ClipImportResult>('/clips/import-upload', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        onUploadProgress: (e) => {
          if (onProgress && e.total) {
            onProgress(Math.round((e.loaded * 100) / e.total));
          }
        },
      })
      .then((r) => r.data);
  },

  /** 从服务端可访问的本地路径导入视频（免上传，复制进素材目录）。 */
  importLocal: (file_paths: string[], artist?: string) =>
    api
      .post<ClipImportResult>('/clips/import-local', { file_paths, artist })
      .then((r) => r.data),
};

export interface ClipImportResult {
  created: Clip[];
  skipped: { filename: string; reason: string }[];
  total: number;
  ok: boolean;
}
