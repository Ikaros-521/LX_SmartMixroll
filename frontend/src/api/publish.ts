import { api } from './client';

export interface PublishInfoResult {
  ok: boolean;
  job_id: string;
}

export interface PublishInfoSaved {
  ok: boolean;
  publish_title: string | null;
  publish_description: string | null;
  publish_tags: string[];
}

export const publishApi = {
  /** 一键生成标题/简介/标签（异步任务，返回 job_id） */
  generateInfo: (pid: string) =>
    api.post<PublishInfoResult>(`/mix/${pid}/publish-info`).then((r) => r.data),

  /** 一键生成横屏/竖屏封面（异步任务，返回 job_id）；labelMode: title_artist(歌名+歌手)/title(仅歌名) */
  generateCover: (pid: string, labelMode?: 'title_artist' | 'title') =>
    api.post<PublishInfoResult>(`/mix/${pid}/cover`, { label_mode: labelMode }).then((r) => r.data),

  /** 手动编辑发布信息（直接落库） */
  updatePublish: (pid: string, data: { title?: string; description?: string; tags?: string[] }) =>
    api.patch<PublishInfoSaved>(`/mix/${pid}/publish`, data).then((r) => r.data),

  /** 清除已生成的封面 */
  removeCover: (pid: string) =>
    api.delete<{ ok: boolean }>(`/mix/${pid}/cover`).then((r) => r.data),
};
