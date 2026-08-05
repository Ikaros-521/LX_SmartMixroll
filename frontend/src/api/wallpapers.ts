import { api } from './client';
import type { Page, Wallpaper, MaterialMeta } from '@/types';

export interface WallpaperListParams {
  keyword?: string;
  source?: string;
  theme?: string;
  status?: string;
  page?: number;
  page_size?: number;
}

export const wallpapersApi = {
  list: (params: WallpaperListParams = {}) =>
    api.get<Page<Wallpaper>>('/wallpapers', { params }).then((r) => r.data),

  get: (id: string) => api.get<Wallpaper>(`/wallpapers/${id}`).then((r) => r.data),

  update: (id: string, data: {
    theme?: string | null;
    tags?: string[];
    width?: number | null;
    height?: number | null;
    duration?: number | null;
  }) => api.patch<Wallpaper>(`/wallpapers/${id}`, data).then((r) => r.data),

  remove: (id: string) => api.delete(`/wallpapers/${id}`).then((r) => r.data),

  removeBatch: (ids: string[]) =>
    api.post<{ message: string }>('/wallpapers/batch-delete', { ids }).then((r) => r.data),

  search: (keyword: string, source = 'pexels', limit = 20, theme?: string) =>
    api
      .post<{ job_id: string; ok: boolean }>('/wallpapers/search', {
        keyword,
        source,
        limit,
        theme,
      })
      .then((r) => r.data),

  searchPreview: (
    keyword: string,
    source: 'pixabay' | 'pexels' = 'pixabay',
    mediaType: 'image' | 'video' = 'image',
    limit = 24,
    orientation?: 'all' | 'horizontal' | 'vertical'
  ) =>
    api
      .post<{ materials: MaterialMeta[]; total: number }>('/wallpapers/search-preview', {
        keyword,
        source,
        media_type: mediaType,
        limit,
        orientation,
      })
      .then((r) => r.data),

  downloadBatch: (materials: MaterialMeta[]) =>
    api
      .post<{ job_id: string; ok: boolean }>('/wallpapers/download-batch', { materials })
      .then((r) => r.data),

  importLocal: (data: { file_path: string; theme?: string; copy?: boolean }) =>
    api
      .post<Wallpaper>('/wallpapers/import-local', data)
      .then((r) => r.data),

  /** 回填缺失的像素信息（width/height/duration）给存量素材 */
  backfillMeta: (ids?: string[], limit = 500) =>
    api
      .post<{
        updated: { id: string; width: number; height: number }[];
        missing: string[];
        failed: string[];
        total: number;
        ok: boolean;
      }>('/wallpapers/backfill-meta', { ids, limit })
      .then((r) => r.data),
};
