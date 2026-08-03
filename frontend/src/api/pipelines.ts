import { api } from './client';
import type { Page } from '@/types';

export interface PipelineConfig {
  source: string;
  keyword: string;
  crawl_limit: number;
  ratio: '16:9' | '9:16';
  mode: 'full' | 'high_chorus';
  skip_existing_render: boolean;
  mix: {
    name?: string;
    sort: string;
    transition: string;
    transition_duration: number;
    max_count?: number | null;
    max_total_duration?: number | null;
  };
}

export interface Pipeline {
  id: string;
  name: string;
  description: string | null;
  config: PipelineConfig;
  last_run_id: string | null;
  last_run_at: string | null;
  created_at: string | null;
}

export interface PipelineListParams {
  page?: number;
  page_size?: number;
}

export const pipelinesApi = {
  list: (params: PipelineListParams = {}) =>
    api.get<Page<Pipeline>>('/pipelines', { params }).then((r) => r.data),

  get: (id: string) => api.get<Pipeline>(`/pipelines/${id}`).then((r) => r.data),

  create: (data: { name: string; description?: string; config: PipelineConfig }) =>
    api.post<Pipeline>('/pipelines', data).then((r) => r.data),

  update: (id: string, data: { name?: string; description?: string; config?: Partial<PipelineConfig> }) =>
    api.patch<Pipeline>(`/pipelines/${id}`, data).then((r) => r.data),

  remove: (id: string) => api.delete(`/pipelines/${id}`).then((r) => r.data),

  run: (id: string) =>
    api.post<{ job_id: string; ok: boolean }>(`/pipelines/${id}/run`).then((r) => r.data),
};
