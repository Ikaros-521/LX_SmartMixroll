// 视频发布 API（浏览器自动化）：账号管理 + 发布任务
// 对应后端 /api/v1/publish/* 路由（routes/bili_publish.py）
import { api } from './client';

// ── 浏览器/平台状态 ──────────────────────────────────────────────
export interface BrowserStatus {
  ready: boolean;
  kind: string;            // chrome / msedge / chromium / none
  label: string;           // 本地 Chrome / 本地 Edge / 内置 Chromium
  channel: string | null;
  has_local_chrome: boolean;
  has_local_edge: boolean;
  has_bundled_chromium: boolean;
  detected_proxy: string | null;
}

export interface PlatformInfo {
  platform: string;
  label: string;
  implemented: boolean;
  risk: string;
  has_account: boolean;
}

export interface PublishStatus {
  ready: boolean;
  browser: BrowserStatus;
  platforms: PlatformInfo[];
  implemented_platforms: string[];
}

// ── 账号 ────────────────────────────────────────────────────────
export interface PublishAccount {
  platform: string;
  account: string;
  login_status: 'logged_in' | 'expired';
  display_name: string | null;
  last_login_at: string | null;
  last_used_at: string | null;
  last_error: string | null;
}

// ── 发布任务 ────────────────────────────────────────────────────
export interface PublishTaskItem {
  platform: string;
  account: string;
  title?: string | null;
  description?: string | null;
  tags?: string[] | null;
  cover_path?: string | null;
  publish_strategy?: string;
  publish_date?: string | null;
}

export interface PublishTaskResultItem {
  platform: string;
  account: string;
  status: string;        // success | failed | skipped
  message: string;
  url?: string | null;
  duration_sec?: number;
}

export interface PublishTask {
  id: string;
  video_path: string;
  video_name: string | null;
  mix_project_id: string | null;
  status: string;        // pending / running / succeeded / failed / partial / cancelled
  progress_pct: number;
  log: string;
  items_json?: PublishTaskItem[];
  progress_json?: Record<string, unknown>;
  result_json?: { task_id: string; status: string; items: PublishTaskResultItem[] };
  running?: boolean;
  created_at: string;
  updated_at: string;
}

export const biliPublishApi = {
  // ── 状态 ──
  getStatus: () =>
    api.get<PublishStatus>('/publish/status').then((r) => r.data),

  // ── 账号 ──
  listAccounts: (platform?: string) =>
    api.get<{ accounts: PublishAccount[] }>('/publish/accounts', {
      params: platform ? { platform } : undefined,
    }).then((r) => r.data.accounts),

  /** 触发扫码登录（异步拉起可见浏览器，返回后用户去浏览器扫码） */
  login: (platform: string, account: string) =>
    api.post<{ message: string; account: string }>(
      `/publish/accounts/${platform}/login`, { account }
    ).then((r) => r.data),

  /** 校验登录态是否仍有效（会打开浏览器，稍慢） */
  checkLogin: (platform: string, account: string) =>
    api.post<{ valid: boolean; message?: string }>(
      `/publish/accounts/${platform}/check`, { account }
    ).then((r) => r.data),

  /** 重命名账号显示名 */
  updateAccount: (platform: string, account: string, display_name: string | null) =>
    api.patch(`/publish/accounts/${platform}/${account}`, { display_name }).then((r) => r.data),

  /** 删除账号（清 cookie + DB 记录） */
  deleteAccount: (platform: string, account: string) =>
    api.delete(`/publish/accounts/${platform}/${account}`).then((r) => r.data),

  // ── 发布任务 ──
  /** 创建发布任务（提交 JOB_PUBLISH，返回 job_id 供前端追踪进度） */
  createTask: (data: {
    project_id: string;
    items?: PublishTaskItem[];
    headless?: boolean;
  }) =>
    api.post<{ job_id: string; project_id: string; status: string }>(
      '/publish/tasks', data
    ).then((r) => r.data),

  listTasks: (params: { limit?: number; offset?: number } = {}) =>
    api.get<{ tasks: PublishTask[]; total: number }>(
      '/publish/tasks', { params }
    ).then((r) => r.data.tasks),

  getTask: (id: string) =>
    api.get<PublishTask>(`/publish/tasks/${id}`).then((r) => r.data),

  cancelTask: (id: string) =>
    api.delete<{ cancelled: boolean }>(`/publish/tasks/${id}`).then((r) => r.data),
};
