// 全局：监听任务终态，按 type 自动失效对应列表查询。
//
// 解决两个问题：
// 1. 任务完成瞬间 refetchInterval 立刻停止，会错过"最后一刷"
//    —— 这里在 job 变终态时主动 invalidate 一次
// 2. 用户停在某页面时，后台其他任务完成也能自动刷新该页对应数据
//
// 挂载在 App 顶层（与 useJobStream 同级），全程只跑一份。
import { useEffect, useRef } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useJobsStore } from '@/stores/jobsStore';

const TERMINAL = new Set(['success', 'failed', 'interrupted', 'canceled']);

// 任务类型 → 完成后需要刷新的 react-query key 前缀
const JOB_TO_QUERY_KEYS: Record<string, string[]> = {
  crawl_song: ['songs'],
  download_songs: ['songs'],
  crawl_wallpaper: ['wallpapers'],
  download_wallpapers: ['wallpapers'],
  render_clip: ['clips'],
  render_mix: ['mix'],
  pipeline: ['songs', 'clips', 'pipelines'],
  generate_cover: ['mix'],
  publish: ['publish', 'mix'],
};

export function useJobDoneInvalidator(): void {
  const qc = useQueryClient();
  const jobs = useJobsStore((s) => s.jobs);
  // 记录每个 job 上次见到的 status，只在新变终态时触发一次
  const prevStatus = useRef<Record<string, string>>({});

  useEffect(() => {
    for (const j of Object.values(jobs)) {
      const prev = prevStatus.current[j.id];
      // 首次见到就是终态（如页面后载入已完成任务）不触发，只在 running→终态 时触发
      if (prev && !TERMINAL.has(prev) && TERMINAL.has(j.status)) {
        const keys = JOB_TO_QUERY_KEYS[j.type] ?? [];
        for (const k of keys) {
          qc.invalidateQueries({ queryKey: [k] });
        }
      }
      prevStatus.current[j.id] = j.status;
    }
  }, [jobs, qc]);
}
