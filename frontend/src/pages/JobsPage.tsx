import { useEffect, useState } from 'react';
import { Button, Popconfirm, Space, Table, Tag, Typography } from 'antd';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { jobsApi } from '@/api/jobs';
import { RefreshButton } from '@/components/RefreshButton';
import { JOB_TYPE_LABEL, STATUS_COLOR, STATUS_LABEL } from '@/api/client';
import { useJobsStore } from '@/stores/jobsStore';
import dayjs from 'dayjs';
import type { Job } from '@/types';

// 把任务 result 摘要成一行可读统计（下载/爬取类任务）
function formatJobResult(j: Job): string {
  const r = j.result as Record<string, unknown> | null | undefined;
  if (!r) return '';
  const d = r.downloaded as number | undefined;
  const s = r.skipped as number | undefined;
  const f = r.failed as number | undefined;
  if (d !== undefined || s !== undefined || f !== undefined) {
    return `✓${d ?? 0} 成功 · ${s ?? 0} 跳过 · ${f ?? 0} 失败`;
  }
  return '';
}

export default function JobsPage() {
  const qc = useQueryClient();
  const [page, setPage] = useState(1);
  const jobs = useJobsStore((s) => s.jobs);
  const applyEvent = useJobsStore((s) => s.applyEvent);

  const { data, isLoading } = useQuery({
    queryKey: ['jobs', page],
    queryFn: () => jobsApi.list({ page, page_size: 20 }),
    // 运行中任务每 2s 刷新一次（SSE 兜底）
    refetchInterval: (q) => {
      const hasRunning = (q.state.data?.items ?? []).some(
        (j) => j.status === 'running' || j.status === 'pending'
      );
      return hasRunning ? 2000 : false;
    },
  });

  // 列表数据同步进 store，让 SSE 能基于现有 type 更新
  useEffect(() => {
    if (data?.items) {
      // 仅初始化 type 信息，progress/status 以 SSE 为准
      useJobsStore.getState().syncFromList(data.items);
    }
  }, [data]);

  const cancelMut = async (id: string) => {
    await jobsApi.cancel(id);
    qc.invalidateQueries({ queryKey: ['jobs'] });
  };

  const merged = (data?.items ?? []).map((j) => {
    const live = jobs[j.id];
    if (!live) return j;
    return {
      ...j,
      status: (live.status as Job['status']) ?? j.status,
      progress: live.progress ?? j.progress,
      message: live.message ?? j.message,
      result: live.result ?? j.result ?? null,
    };
  });

  return (
    <div>
      <Space className="page-toolbar">
        <Typography.Text type="secondary">
          所有异步任务（爬取 / 合成 / 混排）的执行记录。运行中任务通过 SSE 实时刷新进度。
        </Typography.Text>
        <RefreshButton queryKeys={[['jobs']]} />
      </Space>

      <Table<Job>
        rowKey="id"
        loading={isLoading}
        dataSource={merged}
        pagination={{
          current: page, pageSize: 20, total: data?.total ?? 0,
          onChange: setPage, showTotal: (t) => `共 ${t} 条`,
        }}
        columns={[
          {
            title: '类型', dataIndex: 'type', width: 110, render: (v) =>
              JOB_TYPE_LABEL[v] ?? v,
          },
          {
            title: '状态', dataIndex: 'status', width: 100, render: (v) =>
              <Tag color={STATUS_COLOR[v]}>{STATUS_LABEL[v] ?? v}</Tag>,
          },
          {
            title: '进度', width: 200, render: (_, r) => {
              if (r.status === 'running' || r.status === 'pending') {
                return (
                  <Typography.Text>
                    {Math.round((r.progress ?? 0) * 100)}% {r.message ?? ''}
                  </Typography.Text>
                );
              }
              const stat = formatJobResult(r);
              return (
                <div>
                  <Typography.Text type="secondary">{r.message ?? '-'}</Typography.Text>
                  {stat && (
                    <div>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        {stat}
                      </Typography.Text>
                    </div>
                  )}
                </div>
              );
            },
          },
          {
            title: '创建时间', dataIndex: 'created_at', width: 170, render: (v) =>
              v ? dayjs(v).format('MM-DD HH:mm:ss') : '-',
          },
          {
            title: '完成时间', dataIndex: 'finished_at', width: 170, render: (v) =>
              v ? dayjs(v).format('MM-DD HH:mm:ss') : '-',
          },
          {
            title: '操作', width: 100, render: (_, r) =>
              r.status === 'running' || r.status === 'pending' ? (
                <Popconfirm title="取消该任务？" onConfirm={() => cancelMut(r.id)}>
                  <Button type="link" danger size="small">取消</Button>
                </Popconfirm>
              ) : (
                <Typography.Text type="secondary">-</Typography.Text>
              ),
          },
        ]}
      />
    </div>
  );
}
