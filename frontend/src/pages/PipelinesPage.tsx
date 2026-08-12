import { useState } from 'react';
import {
  Button,
  Card,
  Col,
  Drawer,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Progress,
  Row,
  Select,
  Space,
  Tag,
  Typography,
  App,
} from 'antd';
import {
  PlayCircleOutlined,
  PlusOutlined,
  EditOutlined,
  DeleteOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { pipelinesApi, type Pipeline, type PipelineConfig } from '@/api/pipelines';
import { RefreshButton } from '@/components/RefreshButton';
import { useJobsStore } from '@/stores/jobsStore';

export default function PipelinesPage() {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [createOpen, setCreateOpen] = useState(false);
  const [editTarget, setEditTarget] = useState<Pipeline | null>(null);
  const [form] = Form.useForm();
  const jobs = useJobsStore((s) => s.jobs);

  const { data, isLoading } = useQuery({
    queryKey: ['pipelines'],
    queryFn: () => pipelinesApi.list({ page_size: 100 }),
    refetchInterval: (q) => {
      const hasActive = Object.values(jobs).some(
        (j) => j.type === 'pipeline' && (j.status === 'running' || j.status === 'pending')
      );
      return hasActive ? 2000 : false;
    },
  });

  const createMut = useMutation({
    mutationFn: (v: any) => pipelinesApi.create({
      name: v.name,
      description: v.description,
      config: _buildConfig(v),
    }),
    onSuccess: () => {
      message.success('流水线已创建');
      setCreateOpen(false);
      form.resetFields();
      qc.invalidateQueries({ queryKey: ['pipelines'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const updateMut = useMutation({
    mutationFn: ({ id, v }: { id: string; v: any }) =>
      pipelinesApi.update(id, { name: v.name, description: v.description, config: _buildConfig(v) }),
    onSuccess: () => {
      message.success('已保存');
      setEditTarget(null);
      form.resetFields();
      qc.invalidateQueries({ queryKey: ['pipelines'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const runMut = useMutation({
    mutationFn: (id: string) => pipelinesApi.run(id),
    onSuccess: (res) => {
      message.success(`流水线已启动: ${res.job_id.slice(0, 8)}…`);
      qc.invalidateQueries({ queryKey: ['pipelines'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const delMut = useMutation({
    mutationFn: (id: string) => pipelinesApi.remove(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['pipelines'] }),
  });

  const openEdit = (p: Pipeline) => {
    setEditTarget(p);
    const c = p.config;
    form.setFieldsValue({
      name: p.name,
      description: p.description,
      keyword: c.keyword,
      source: c.source,
      crawl_limit: c.crawl_limit,
      ratio: c.ratio,
      mode: c.mode,
      mix_name: c.mix?.name,
      sort: c.mix?.sort,
      transition: c.mix?.transition,
      transition_duration: c.mix?.transition_duration,
      max_count: c.mix?.max_count,
    });
  };

  const openCreate = () => {
    setCreateOpen(true);
    form.resetFields();
    form.setFieldsValue({
      source: 'netease', crawl_limit: 5, ratio: '16:9', mode: 'full',
      sort: 'heat_desc', transition: 'xfade', transition_duration: 0.5,
      skip_existing_render: true,
    });
  };

  return (
    <div>
      <Space className="page-toolbar">
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
          新建流水线
        </Button>
        <Typography.Text type="secondary">
          一键完成：搜索下载 → 批量合成 → 自动混排 → 输出长视频
        </Typography.Text>
        <RefreshButton queryKeys={[['pipelines']]} />
      </Space>

      <Row gutter={[16, 16]}>
        {(data?.items ?? []).map((p) => {
          const job = p.last_run_id ? jobs[p.last_run_id] : null;
          const running = job && (job.status === 'running' || job.status === 'pending');
          return (
            <Col key={p.id} xs={24} md={12} lg={8}>
              <Card
                title={
                  <Space>
                    <ThunderboltOutlined style={{ color: '#5b6cff' }} />
                    {p.name}
                  </Space>
                }
                actions={[
                  <Button
                    type="text" icon={<PlayCircleOutlined />}
                    disabled={!!running}
                    onClick={() => runMut.mutate(p.id)}
                    loading={runMut.isPending && runMut.variables === p.id}
                  >
                    {running ? '运行中' : '一键执行'}
                  </Button>,
                  <Button type="text" icon={<EditOutlined />} onClick={() => openEdit(p)}>
                    编辑
                  </Button>,
                  <Popconfirm title="删除该流水线？" onConfirm={() => delMut.mutate(p.id)}>
                    <Button type="text" danger icon={<DeleteOutlined />} />
                  </Popconfirm>,
                ]}
              >
                <Typography.Paragraph type="secondary" style={{ minHeight: 40, marginBottom: 8 }}>
                  {p.description || `搜索「${p.config.keyword}」`}
                </Typography.Paragraph>
                <Space wrap size={[4, 4]}>
                  <Tag color="blue">{p.config.keyword}</Tag>
                  <Tag>{p.config.ratio}</Tag>
                  <Tag color={p.config.mode === 'high_chorus' ? 'orange' : 'default'}>
                    {p.config.mode === 'high_chorus' ? '高潮' : '完整'}
                  </Tag>
                  <Tag>×{p.config.crawl_limit}</Tag>
                  {p.config.mix?.transition === 'xfade' && <Tag color="purple">交叉</Tag>}
                </Space>
                {running && job && (
                  <Progress
                    percent={Math.round((job.progress ?? 0) * 100)}
                    size="small" status="active"
                    format={() => job.message?.slice(0, 20) || ''}
                    style={{ marginTop: 8 }}
                  />
                )}
              </Card>
            </Col>
          );
        })}
        {!isLoading && (data?.items ?? []).length === 0 && (
          <Col span={24}>
            <Card>
              <Typography.Text type="secondary">
                还没有流水线。点击「新建流水线」创建第一个，配置好关键词和数量后即可一键生成完整长视频。
              </Typography.Text>
            </Card>
          </Col>
        )}
      </Row>

      {/* 创建/编辑共用表单 */}
      <Modal
        title={editTarget ? '编辑流水线' : '新建流水线'}
        open={createOpen || !!editTarget}
        onCancel={() => { setCreateOpen(false); setEditTarget(null); form.resetFields(); }}
        onOk={() => form.submit()}
        confirmLoading={createMut.isPending || updateMut.isPending}
        okText={editTarget ? '保存' : '创建'}
        destroyOnClose
        width={620}
      >
        <Form
          form={form}
          layout="vertical"
          onFinish={(v) => {
            if (editTarget) updateMut.mutate({ id: editTarget.id, v });
            else createMut.mutate(v);
          }}
        >
          <Form.Item name="name" label="流水线名称" rules={[{ required: true, message: '请输入名称' }]}>
            <Input placeholder="如：周杰伦热门5首" />
          </Form.Item>
          <Form.Item name="description" label="描述（可选）">
            <Input placeholder="一句话说明" />
          </Form.Item>

          <Typography.Title level={5} style={{ marginTop: 8 }}>① 搜索下载</Typography.Title>
          <Space style={{ width: '100%' }} styles={{ item: { flex: 1 } }}>
            <Form.Item name="keyword" label="搜索关键词" rules={[{ required: true }]} style={{ flex: 2 }}>
              <Input placeholder="歌名/歌手，如 周杰伦" />
            </Form.Item>
            <Form.Item name="crawl_limit" label="下载数量" style={{ flex: 1 }}>
              <InputNumber min={1} max={30} style={{ width: '100%' }} />
            </Form.Item>
          </Space>
          <Form.Item name="source" label="音乐源">
            <Select options={[{ value: 'netease', label: '网易云' }, { value: 'kuwo', label: '酷我' }]} />
          </Form.Item>

          <Typography.Title level={5}>② 合成</Typography.Title>
          <Space style={{ width: '100%' }} styles={{ item: { flex: 1 } }}>
            <Form.Item name="ratio" label="宽高比" style={{ flex: 1 }}>
              <Select options={[
                { value: '16:9', label: '16:9 横屏' },
                { value: '9:16', label: '9:16 竖屏' },
              ]} />
            </Form.Item>
            <Form.Item name="mode" label="播放模式" style={{ flex: 1 }}>
              <Select options={[
                { value: 'full', label: '完整播放' },
                { value: 'high_chorus', label: '截取高潮' },
              ]} />
            </Form.Item>
          </Space>

          <Typography.Title level={5}>③ 混排输出</Typography.Title>
          <Form.Item name="mix_name" label="长视频名称（可选）">
            <Input placeholder="默认用「流水线名 合集」" />
          </Form.Item>
          <Space style={{ width: '100%' }} styles={{ item: { flex: 1 } }}>
            <Form.Item name="sort" label="排序" style={{ flex: 1 }}>
              <Select options={[
                { value: 'heat_desc', label: '热度降序' },
                { value: 'title_asc', label: '标题升序' },
                { value: 'random', label: '随机' },
              ]} />
            </Form.Item>
            <Form.Item name="transition" label="转场" style={{ flex: 1 }}>
              <Select options={[
                { value: 'xfade', label: '交叉淡化' },
                { value: 'fade', label: '淡入淡出' },
                { value: 'none', label: '无' },
              ]} />
            </Form.Item>
            <Form.Item name="transition_duration" label="转场秒数" style={{ flex: 1 }}>
              <InputNumber min={0} max={3} step={0.1} style={{ width: '100%' }} />
            </Form.Item>
          </Space>
          <Form.Item name="max_count" label="最多片段数（可空=不限）">
            <InputNumber min={1} max={200} style={{ width: '100%' }} placeholder="不限" />
          </Form.Item>

          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            ℹ️ 执行流程：搜索下载 → 批量合成（受并发限制排队）→ 混排拼接。全程进度在卡片和「任务」页可见。
          </Typography.Text>
        </Form>
      </Modal>
    </div>
  );
}

function _buildConfig(v: any): PipelineConfig {
  return {
    source: v.source || 'netease',
    keyword: v.keyword,
    crawl_limit: v.crawl_limit || 5,
    ratio: v.ratio,
    mode: v.mode,
    skip_existing_render: true,
    mix: {
      name: v.mix_name || undefined,
      sort: v.sort || 'heat_desc',
      transition: v.transition || 'xfade',
      transition_duration: v.transition_duration ?? 0.5,
      max_count: v.max_count || null,
    },
  };
}
