// SSE 订阅 hook：连接后端 /jobs/stream/events，把进度推入全局 store
import { useEffect } from 'react';
import { useJobsStore } from '@/stores/jobsStore';
import type { JobProgressEvent } from '@/types';

let es: EventSource | null = null;
let refCount = 0;

export function useJobStream(): void {
  const applyEvent = useJobsStore((s) => s.applyEvent);
  const setConnected = useJobsStore((s) => s.setConnected);

  useEffect(() => {
    refCount += 1;
    if (!es) {
      es = new EventSource('/api/v1/jobs/stream/events');
      es.onopen = () => setConnected(true);
      es.onerror = () => setConnected(false);
      es.onmessage = (e) => {
        // 忽略心跳注释行（不会进 onmessage），实际是 JSON
        try {
          const data = JSON.parse(e.data) as JobProgressEvent;
          applyEvent(data);
        } catch {
          /* keep-alive 或非 JSON，忽略 */
        }
      };
    }
    return () => {
      refCount -= 1;
      if (refCount <= 0 && es) {
        es.close();
        es = null;
        refCount = 0;
      }
    };
  }, [applyEvent, setConnected]);
}
