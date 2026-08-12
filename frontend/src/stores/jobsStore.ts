// 任务进度全局 store：通过 SSE 实时更新，所有页面共享
import { create } from 'zustand';
import type { Job, JobProgressEvent } from '@/types';

interface JobsState {
  // 正在追踪的任务: job_id -> 最新状态
  jobs: Record<string, Pick<Job, 'id' | 'type' | 'status' | 'progress' | 'message' | 'result'>>;
  // 已连接 SSE
  connected: boolean;

  applyEvent: (ev: JobProgressEvent) => void;
  setConnected: (v: boolean) => void;
  /** 列表查询后批量同步（避免重复拉取） */
  syncFromList: (list: Job[]) => void;
  clear: () => void;
}

export const useJobsStore = create<JobsState>((set) => ({
  jobs: {},
  connected: false,

  applyEvent: (ev) =>
    set((s) => {
      const prev = s.jobs[ev.job_id];
      return {
        jobs: {
          ...s.jobs,
          [ev.job_id]: {
            id: ev.job_id,
            type: ev.type ?? prev?.type ?? '',
            status: ev.status as Job['status'],
            progress: ev.progress ?? prev?.progress ?? 0,
            message: ev.message ?? prev?.message ?? null,
            result: ev.result !== undefined ? ev.result : prev?.result ?? null,
          },
        },
      };
    }),

  setConnected: (v) => set({ connected: v }),

  syncFromList: (list) =>
    set((s) => {
      const next = { ...s.jobs };
      for (const j of list) {
        // 仅在本地没有更新时同步，避免覆盖 SSE 实时数据
        if (!next[j.id] || next[j.id].progress <= j.progress) {
          next[j.id] = {
            id: j.id,
            type: j.type,
            status: j.status,
            progress: j.progress,
            message: j.message,
            result: j.result ?? null,
          };
        }
      }
      return { jobs: next };
    }),

  clear: () => set({ jobs: {} }),
}));
