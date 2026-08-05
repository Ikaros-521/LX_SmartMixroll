import { api } from './client';

export interface EncoderInfo {
  video_encoder: string;
  is_hardware: boolean;
  preset: string;
  name: string;
  reason: string;
}

export interface OpenPathRequest {
  path: string;
  select_in_folder?: boolean;
}

export const systemApi = {
  encoder: () => api.get<EncoderInfo>('/system/encoder').then((r) => r.data),
  openPath: (data: OpenPathRequest) =>
    api.post<{ ok: boolean; opened: string }>('/system/open-path', data).then((r) => r.data),
};
