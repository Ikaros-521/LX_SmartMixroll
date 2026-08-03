import { api } from './client';
import type { Template } from '@/types';

export const templatesApi = {
  list: () =>
    api.get<{ items: Template[] }>('/templates').then((r) => r.data.items),

  get: (id: string) => api.get<Template>(`/templates/${id}`).then((r) => r.data),

  remove: (id: string) => api.delete(`/templates/${id}`).then((r) => r.data),
};
