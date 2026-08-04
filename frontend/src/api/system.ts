import { api } from './client';

export interface EncoderInfo {
  video_encoder: string;
  is_hardware: boolean;
  preset: string;
  name: string;
  reason: string;
}

export const systemApi = {
  encoder: () => api.get<EncoderInfo>('/system/encoder').then((r) => r.data),
};
