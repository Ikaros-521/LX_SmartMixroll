import { useState } from 'react';
import {
  Button,
  Drawer,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Typography,
  App,
} from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { mixApi } from '@/api/mix';
import { useJobsStore } from '@/stores/jobsStore';
import type { MixProject } from '@/types';

export default function MixPage() {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [page, setPage] = useState(1);
  const [createOpen, setCreateOpen] = useState(false);
  const [form] = Form.useForm();

  const { data, isLoading } = useQuery({
    queryKey: ['mix', page],
    queryFn: () => mixApi.list({ page, page_size: 20 }),
  });

  const createMut = useMutation({
    mutationFn: (v: {
      name: string;
      ratio: '16:9' | '9:16';
      sort: 'heat_desc' | 'random' | 'title_asc';
      max_count?: number;
      max_total_duration?: number;
    }) =>
      mixApi.create({
        name: v.name,
        ratio: v.ratio,
        rule: {
          filter: {},
          sort: v.sort,
          max_count: v.max_count ?? null,
          max_total_duration: v.max_total_duration ?? null,
        },
      }),
    onSuccess: () => {
      message.success('已创建混排项目');
      setCreateOpen(false);
      form.resetFields();
      qc.invalidateQueries({ queryKey: ['mix'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const renderMut = useMutation({
    mutationFn: (id: string) => mixApi.render(id),
    onSuccess: (res) => {
      message.success(`已提交混排任务: ${res.job_id.slice(0, 8)}…`);
      qc.invalidateQueries({ queryKey: ['mix'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const delMut = useMutation({
    mutationFn: (id: string) => mixApi.remove(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['mix'] }),
  });

  const statusTag = (s: MixProject['status']) => {
    const map: Record<string, string> = {
      draft: 'default', queued: 'processing', rendering: 'processing',
      ready: 'success', error: 'error',
    };
    const label: Record<string, string> = {
      draft: '草稿', queued: '排队', rendering: '合成中', ready: '就绪', error: '错误',
    };
    return <Tag color={map[s]}>{label[s] ?? s}</Tag>;
  };

  return (
    <div>
      <Space className="page-toolbar">
        <Button type="primary" onClick={() => setCreateOpen(true)}>新建混排项目</Button>
        <Typography.Text type="secondary">
          阶段 0：可创建项目。阶段 2 起接入真实筛选规则与拼接引擎。
        </Typography.Text>
      </Space>

      <Table<MixProject>
        rowKey="id"
        loading={isLoading}
        dataSource={data?.items}
        pagination={{
          current: page, pageSize: 20, total: data?.total ?? 0,
          onChange: setPage, showTotal: (t) => `共 ${t} 条`,
        }}
        columns={[
          { title: '项目名', dataIndex: 'name', ellipsis: true },
          { title: '宽高比', dataIndex: 'ratio', width: 90, render: (v) => <Tag>{v}</Tag> },
          {
            title: '排序规则', width: 130, render: (_, r) => {
              const map: Record<string, string> = {
                heat_desc: '热度↓', random: '随机', title_asc: '标题↑', custom: '自定义',
              };
              return map[r.rule.sort] ?? r.rule.sort;
            },
          },
          {
            title: '片段数', dataIndex: 'clip_count', width: 80,
            render: (v) => v ?? '-',
          },
          {
            title: '总时长', width: 100, render: (_, r) =>
              r.total_duration ? `${(r.total_duration / 60).toFixed(1)}min` : '-',
          },
          { title: '状态', dataIndex: 'status', width: 100, render: (_, r) => statusTag(r.status) },
          {
            title: '操作', width: 160, render: (_, r) => (
              <Space size="small">
                <Button
                  type="link"
                  size="small"
                  onClick={() => renderMut.mutate(r.id)}
                  disabled={r.status === 'rendering' || r.status === 'queued'}
                >
                  生成
                </Button>
                <Popconfirm title="删除该项目？" onConfirm={() => delMut.mutate(r.id)}>
                  <Button type="link" danger size="small">删除</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />

      <Modal
        title="新建混排项目"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={createMut.isPending}
        okText="创建"
        destroyOnClose
      >
        <Form
          form={form}
          layout="vertical"
          onFinish={(v) => createMut.mutate(v)}
          initialValues={{ ratio: '16:9', sort: 'heat_desc' }}
        >
          <Form.Item name="name" label="项目名" rules={[{ required: true, message: '请输入项目名' }]}>
            <Input placeholder="如：热门华语 30 首" />
          </Form.Item>
          <Form.Item name="ratio" label="输出宽高比">
            <Select
              options={[
                { value: '16:9', label: '16:9 横屏' },
                { value: '9:16', label: '9:16 竖屏' },
              ]}
            />
          </Form.Item>
          <Form.Item name="sort" label="排序规则">
            <Select
              options={[
                { value: 'heat_desc', label: '按热度降序' },
                { value: 'random', label: '随机' },
                { value: 'title_asc', label: '按标题升序' },
              ]}
            />
          </Form.Item>
          <Space style={{ width: '100%' }} styles={{ item: { flex: 1 } }}>
            <Form.Item name="max_count" label="最多片段数" style={{ flex: 1 }}>
              <InputNumber min={1} max={200} style={{ width: '100%' }} placeholder="不限" />
            </Form.Item>
            <Form.Item name="max_total_duration" label="最长总时长(秒)" style={{ flex: 1 }}>
              <InputNumber min={10} style={{ width: '100%' }} placeholder="不限" />
            </Form.Item>
          </Space>
        </Form>
      </Modal>
    </div>
  );
}
