import { api } from './client';
import type { Job, Page } from '@/types';

export interface JobListParams {
  status?: string;
  job_type?: string;
  page?: number;
  page_size?: number;
}

export const jobsApi = {
  list: (params: JobListParams = {}) =>
    api.get<Page<Job>>('/jobs', { params }).then((r) => r.data),

  get: (id: string) => api.get<Job>(`/jobs/${id}`).then((r) => r.data),

  cancel: (id: string) =>
    api.post(`/jobs/${id}/cancel`).then((r) => r.data),
};
