// 应用设置 API
// 对应后端 /api/v1/settings/* 路由（routes/settings.py）
import { api } from './client';

// 单个设置字段的元信息（后端返回，供前端渲染表单）
export interface SettingFieldMeta<T = string | number | boolean> {
  value: T;
  label: string;
  group: 'render' | 'publish' | 'other';
  unit: string;
  description: string;
  min?: number | null;
  max?: number | null;
  placeholder?: string | null;
}

// GET /settings 返回的结构：字段名 -> 元信息
export type SettingsResponse = Record<string, SettingFieldMeta>;

// PUT /settings 请求体：所有字段可选
export interface SettingsUpdate {
  video_bitrate?: string;
  video_preset?: string;
  video_fps?: number;
  publish_headless?: boolean;
  publish_timeout_goto?: number;
  publish_timeout_login_scan?: number;
  publish_timeout_upload?: number;
  publish_timeout_publish_btn?: number;
  publish_timeout_selector?: number;
}

export const settingsApi = {
  /** 读取当前设置（含字段元信息） */
  get: () =>
    api.get<{ settings: SettingsResponse }>('/settings').then((r) => r.data.settings),

  /** 部分更新设置（即时生效） */
  update: (data: SettingsUpdate) =>
    api.put<{ settings: SettingsResponse; ok: boolean }>('/settings', data).then((r) => r.data),

  /** 重置为默认值 */
  reset: () =>
    api.post<{ settings: SettingsResponse; ok: boolean }>('/settings/reset').then((r) => r.data),
};
