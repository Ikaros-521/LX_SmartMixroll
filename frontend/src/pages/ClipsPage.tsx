import { useState } from 'react';
import {
  Button,
  Form,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  App,
} from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { clipsApi } from '@/api/clips';
import { songsApi } from '@/api/songs';
import { templatesApi } from '@/api/templates';
import type { Clip } from '@/types';

export default function ClipsPage() {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [page, setPage] = useState(1);
  const [ratio, setRatio] = useState<string>();

  // 合成弹窗
  const [renderOpen, setRenderOpen] = useState(false);
  const [form] = Form.useForm();

  const { data, isLoading } = useQuery({
    queryKey: ['clips', page, ratio],
    queryFn: () => clipsApi.list({ page, page_size: 20, ratio }),
  });

  // 合成弹窗所需依赖
  const songsList = useQuery({
    queryKey: ['songs', 'ready'],
    queryFn: () => songsApi.list({ status: 'ready', page_size: 100 }),
    enabled: renderOpen,
  });
  const templatesList = useQuery({
    queryKey: ['templates'],
    queryFn: templatesApi.list,
    enabled: renderOpen,
  });

  const renderMut = useMutation({
    mutationFn: (v: {
      song_id: string;
      template_id?: string;
      ratio: '16:9' | '9:16';
      mode: 'full' | 'high_chorus';
    }) => clipsApi.render({ ...v }),
    onSuccess: (res) => {
      message.success(`已提交合成任务: ${res.job_id.slice(0, 8)}…`);
      setRenderOpen(false);
      form.resetFields();
      qc.invalidateQueries({ queryKey: ['clips'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const delMut = useMutation({
    mutationFn: (id: string) => clipsApi.remove(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['clips'] }),
  });

  const statusTag = (c: Clip) => {
    const map: Record<string, string> = {
      pending: 'default', rendering: 'processing', ready: 'success', error: 'error',
    };
    const label: Record<string, string> = {
      pending: '排队', rendering: '合成中', ready: '就绪', error: '错误',
    };
    return <Tag color={map[c.status]}>{label[c.status] ?? c.status}</Tag>;
  };

  return (
    <div>
      <Space className="page-toolbar" wrap>
        <Select
          placeholder="宽高比"
          allowClear
          style={{ width: 120 }}
          options={[
            { value: '16:9', label: '16:9 横屏' },
            { value: '9:16', label: '9:16 竖屏' },
          ]}
          onChange={(v) => { setRatio(v); setPage(1); }}
        />
        <Button type="primary" onClick={() => setRenderOpen(true)}>合成单首</Button>
      </Space>

      <Table<Clip>
        rowKey="id"
        loading={isLoading}
        dataSource={data?.items}
        pagination={{
          current: page, pageSize: 20, total: data?.total ?? 0,
          onChange: setPage, showTotal: (t) => `共 ${t} 条`,
        }}
        columns={[
          { title: '歌曲', render: (_, r) => r.song?.title ?? r.song_id, ellipsis: true },
          { title: '歌手', render: (_, r) => r.song?.artist ?? '-', width: 140 },
          { title: '宽高比', dataIndex: 'ratio', width: 90, render: (v) => <Tag>{v}</Tag> },
          {
            title: '模式', dataIndex: 'mode', width: 100, render: (v) =>
              v === 'high_chorus' ? <Tag color="orange">高潮</Tag> : <Tag>完整</Tag>,
          },
          {
            title: '时长', width: 90, render: (_, r) =>
              r.duration ? `${r.duration.toFixed(1)}s` : '-',
          },
          { title: '状态', width: 120, render: (_, r) => statusTag(r) },
          {
            title: '操作', width: 100, render: (_, r) => (
              <Popconfirm title="删除该片段？" onConfirm={() => delMut.mutate(r.id)}>
                <Button type="link" danger size="small">删除</Button>
              </Popconfirm>
            ),
          },
        ]}
      />

      <Modal
        title="合成单首音乐视频"
        open={renderOpen}
        onCancel={() => setRenderOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={renderMut.isPending}
        okText="提交合成"
        destroyOnClose
      >
        <Form
          form={form}
          layout="vertical"
          onFinish={(v) => renderMut.mutate(v)}
          initialValues={{ ratio: '16:9', mode: 'full' }}
        >
          <Form.Item name="song_id" label="歌曲" rules={[{ required: true, message: '请选择歌曲' }]}>
            <Select
              placeholder="选择已就绪的歌曲"
              loading={songsList.isLoading}
              options={(songsList.data?.items ?? []).map((s) => ({
                value: s.id,
                label: `${s.title} - ${s.artist ?? '未知'}`,
              }))}
              showSearch
              optionFilterProp="label"
            />
          </Form.Item>
          <Form.Item name="template_id" label="模板（可选，默认用默认模板）">
            <Select
              allowClear
              placeholder="默认模板"
              loading={templatesList.isLoading}
              options={(templatesList.data ?? []).map((t) => ({
                value: t.id,
                label: `${t.name}${t.is_default ? '（默认）' : ''}`,
              }))}
            />
          </Form.Item>
          <Space style={{ width: '100%' }} styles={{ item: { flex: 1 } }}>
            <Form.Item name="ratio" label="宽高比" style={{ flex: 1 }}>
              <Select
                options={[
                  { value: '16:9', label: '16:9 横屏' },
                  { value: '9:16', label: '9:16 竖屏' },
                ]}
              />
            </Form.Item>
            <Form.Item name="mode" label="模式" style={{ flex: 1 }}>
              <Select
                options={[
                  { value: 'full', label: '完整播放' },
                  { value: 'high_chorus', label: '截取高潮' },
                ]}
              />
            </Form.Item>
          </Space>
          <Tag color="warning">阶段 0：提交后将运行骨架任务，阶段 1 起真正合成视频</Tag>
        </Form>
      </Modal>
    </div>
  );
}
