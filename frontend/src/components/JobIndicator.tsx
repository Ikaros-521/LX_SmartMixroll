// 顶栏：SSE 连接状态 + 当前运行任务数徽标
import { Badge, Space, Tag, Tooltip } from 'antd';
import { useJobsStore } from '@/stores/jobsStore';
import { JOB_TYPE_LABEL, STATUS_LABEL } from '@/api/client';

export function JobIndicator() {
  const connected = useJobsStore((s) => s.connected);
  const jobs = useJobsStore((s) => s.jobs);

  const running = Object.values(jobs).filter(
    (j) => j.status === 'running' || j.status === 'pending'
  );

  return (
    <Space size="small">
      <Tooltip title={connected ? '实时连接正常' : '实时连接断开'}>
        <Badge status={connected ? 'success' : 'error'} />
        <span style={{ fontSize: 12, color: connected ? '#52c41a' : '#ff4d4f' }}>
          实时
        </span>
      </Tooltip>
      {running.length > 0 && (
        <Tooltip
          title={
            <div>
              {running.map((j) => (
                <div key={j.id}>
                  {JOB_TYPE_LABEL[j.type] ?? j.type} ·{' '}
                  {STATUS_LABEL[j.status] ?? j.status} ·{' '}
                  {Math.round((j.progress ?? 0) * 100)}%
                </div>
              ))}
            </div>
          }
        >
          <Tag color="processing">{running.length} 个任务进行中</Tag>
        </Tooltip>
      )}
    </Space>
  );
}
