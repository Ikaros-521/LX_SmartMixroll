import { useEffect, useState, type Key } from 'react';
import dayjs from 'dayjs';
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
  Switch,
  Table,
  Tag,
  Typography,
  Tooltip,
  Alert,
  App,
} from 'antd';
import {
  DownloadOutlined, PlayCircleOutlined, EyeOutlined, ShareAltOutlined,
  FolderOpenOutlined, CopyOutlined, ThunderboltOutlined, RobotOutlined,
} from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { mixApi, type PreviewResult, type PreviewItem } from '@/api/mix';
import { clipsApi } from '@/api/clips';
import { jobsApi } from '@/api/jobs';
import { RefreshButton } from '@/components/RefreshButton';
import { systemApi } from '@/api/system';
import { useJobsStore } from '@/stores/jobsStore';
import SortableClipList from '@/components/SortableClipList';
import PublishDrawer from '@/components/PublishDrawer';
import type { MixProject, MixRule, Clip } from '@/types';

function mediaUrl(path: string | null | undefined): string | null {
  if (!path) return null;
  return '/api/v1/media/file?path=' + encodeURIComponent(path);
}

function fmtDur(s: number | null | undefined): string {
  if (!s) return '-';
  const m = Math.floor(s / 60);
  const sec = Math.round(s % 60);
  return `${m}:${String(sec).padStart(2, '0')}`;
}

export default function MixPage() {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [page, setPage] = useState(1);
  const [createOpen, setCreateOpen] = useState(false);
  const [form] = Form.useForm();
  // ── AI 自动混排 ──
  const [autoOpen, setAutoOpen] = useState(false);
  const [autoForm] = Form.useForm();
  // 提交后跟踪后台任务：进度条由 SSE 实时更新（jobsStore）
  const [autoJobId, setAutoJobId] = useState<string | null>(null);
  const autoJob = useJobsStore((s) => (autoJobId ? s.jobs[autoJobId] : undefined));
  // ── 新建项目·自选片段 ──
  const watchSort = Form.useWatch('sort', form);
  const watchRatio = Form.useWatch('ratio', form);
  const watchTransition = Form.useWatch('transition', form);
  const [pickedClips, setPickedClips] = useState<Clip[]>([]);
  const [pickKeyword, setPickKeyword] = useState<string>();
  const [pickPage, setPickPage] = useState(1);
  const [detailProject, setDetailProject] = useState<MixProject | null>(null);
  const [previewData, setPreviewData] = useState<PreviewResult | null>(null);
  const [publishProjectId, setPublishProjectId] = useState<string | null>(null);
  const jobs = useJobsStore((s) => s.jobs);

  const { data, isLoading } = useQuery({
    queryKey: ['mix', page],
    queryFn: () => mixApi.list({ page, page_size: 20 }),
    refetchInterval: (q) => {
      const hasActive = (q.state.data?.items ?? []).some(
        (p) => p.status === 'rendering' || p.status === 'queued'
      );
      return hasActive ? 2000 : false;
    },
  });

  // 自选片段候选列表（仅新建弹窗打开且 sort=custom 时加载，按表单宽高比过滤 ready 片段）
  const pickerQuery = useQuery({
    queryKey: ['clips', 'mix-picker', pickPage, watchRatio, pickKeyword],
    queryFn: () =>
      clipsApi.list({
        page: pickPage,
        page_size: 10,
        ratio: watchRatio,
        status: 'ready',
        keyword: pickKeyword,
      }),
    enabled: createOpen && watchSort === 'custom',
  });

  // 切换宽高比后已选片段不再匹配，清空重选
  useEffect(() => {
    setPickedClips([]);
  }, [watchRatio]);

  // 已选片段 → SortableClipList 需要的 PreviewItem（顺序即拼接顺序）
  const pickedItems: PreviewItem[] = pickedClips.map((c, idx) => ({
    order: idx,
    clip_id: c.id,
    song_id: c.song_id,
    title: c.song?.title ?? c.song_id,
    artist: c.song?.artist ?? null,
    ratio: c.ratio,
    duration: c.duration,
    transition: idx === 0 ? 'none' : (watchTransition ?? 'xfade'),
  }));

  const reorderPicked = (items: PreviewItem[]) => {
    const byId = new Map(pickedClips.map((c) => [c.id, c]));
    setPickedClips(
      items.map((it) => byId.get(it.clip_id)).filter((c): c is Clip => !!c)
    );
  };

  const removePicked = (clipId: string) => {
    setPickedClips((prev) => prev.filter((c) => c.id !== clipId));
  };

  // 勾选合并：rows 只含当前页记录，已选但不在当前页/搜索结果里的从 pickedClips 保留
  const onPickChange = (keys: Key[], rows: Clip[]) => {
    const byId = new Map(pickedClips.map((c) => [c.id, c]));
    for (const r of rows) byId.set(r.id, r);
    setPickedClips(
      (keys as string[]).map((id) => byId.get(id)).filter((c): c is Clip => !!c)
    );
  };

  // AI 起名：按当前表单规则 dry-run 选片，让 LLM 根据将命中的歌单生成项目名
  const suggestNameMut = useMutation({
    mutationFn: async () => {
      const v = form.getFieldsValue();
      return mixApi.suggestName({
        filter: { ratio: v.ratio },
        sort: v.sort,
        custom_order: v.sort === 'custom' ? pickedClips.map((c) => c.id) : null,
        max_count: v.sort === 'custom' ? null : (v.max_count ?? null),
        transition: v.transition,
        transition_duration: v.transition_duration,
      } as Partial<MixRule>);
    },
    onSuccess: (res) => {
      if (!res.name) {
        message.warning(res.warning || '没有匹配的已就绪片段，无法起名');
        return;
      }
      form.setFieldValue('name', res.name);
      if (res.warning) {
        message.warning(`LLM 不可用（${res.warning}），已用随机兜底名`);
      } else {
        message.success(`已根据 ${res.count} 首歌生成名称，可手动修改`);
      }
    },
    onError: (e: Error) => message.error(e.message),
  });

  // AI 自动混排：数量 + 选填需求描述，后端 LLM 选歌建项目（含标题/简介/标签）并可自动合成
  const autoMut = useMutation({
    mutationFn: (v: { count: number; prompt?: string; ratio: '16:9' | '9:16'; auto_render: boolean }) =>
      mixApi.autoCreate(v),
    onSuccess: (res) => {
      setAutoOpen(false);
      autoForm.resetFields();
      setAutoJobId(res.job_id);
      message.info('AI 正在按需求选歌，完成后自动出现在列表里');
    },
    onError: (e: Error) => message.error(e.message),
  });

  // 跟踪自动混排任务：成功/失败时提示并刷新列表（进度展示靠上方 Alert + 顶栏任务徽标）
  useEffect(() => {
    if (!autoJob) return;
    if (autoJob.status === 'success') {
      const res = autoJob.result as
        | { name?: string; count?: number; warning?: string; note?: string }
        | null
        | undefined;
      qc.invalidateQueries({ queryKey: ['mix'] });
      if (res?.warning) {
        message.warning(`AI 自动混排完成（${res.warning}）`);
      } else {
        message.success(`AI 已创建「${res?.name ?? '混排项目'}」（${res?.count ?? '-'} 首），开始合成`);
      }
      setAutoJobId(null);
    } else if (autoJob.status === 'failed' || autoJob.status === 'interrupted' || autoJob.status === 'canceled') {
      // SSE 事件不带详细 error，拉一次任务详情给用户看原因
      jobsApi
        .get(autoJob.id)
        .then((j) => message.error(`AI 自动混排失败：${j.error?.split('\n')[0] ?? j.message ?? '未知错误'}`))
        .catch(() => message.error('AI 自动混排失败'));
      setAutoJobId(null);
    }
  }, [autoJob?.status, autoJobId]);

  const closeCreateModal = () => {
    setCreateOpen(false);
    setPickedClips([]);
    setPickKeyword(undefined);
    setPickPage(1);
  };

  const createMut = useMutation({
    mutationFn: (v: {
      name: string;
      ratio: '16:9' | '9:16';
      sort: string;
      max_count?: number;
      transition: string;
      transition_duration: number;
      intro_cover?: boolean;
      intro_duration?: number;
      custom_order?: string[];
    }) =>
      mixApi.create({
        name: v.name,
        ratio: v.ratio,
        rule: {
          filter: { ratio: v.ratio },
          sort: v.sort as any,
          // 自选模式按勾选顺序；普通模式 custom_order 置空
          custom_order: v.sort === 'custom' ? v.custom_order : null,
          // 自选模式不受数量上限截断（后端 _select_custom 忽略 max_count）
          max_count: v.sort === 'custom' ? null : (v.max_count ?? null),
          transition: v.transition,
          transition_duration: v.transition_duration,
          intro_cover: v.intro_cover ?? true,
          intro_duration: v.intro_duration ?? 2.0,
        } as MixRule,
      }),
    onSuccess: () => {
      message.success('已创建混排项目');
      closeCreateModal();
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

  const openPathMut = useMutation({
    mutationFn: ({ path, select }: { path: string; select?: boolean }) =>
      systemApi.openPath({ path, select_in_folder: select }),
    onError: (e: Error) => message.error(e.message),
  });

  const copyPath = async (path: string) => {
    try {
      await navigator.clipboard.writeText(path);
      message.success('路径已复制到剪贴板');
    } catch {
      message.error('复制失败，请手动复制');
    }
  };

  const previewMut = useMutation({
    mutationFn: (id: string) => mixApi.previewProject(id),
    onSuccess: (res, pid) => {
      setPreviewData(res);
      setPreviewPid(pid);
      setEditableItems(res.items);
    },
    onError: (e: Error) => message.error(e.message),
  });

  const [previewPid, setPreviewPid] = useState<string | null>(null);
  const [editableItems, setEditableItems] = useState<PreviewItem[] | null>(null);

  const saveOrderMut = useMutation({
    mutationFn: ({ pid, items, currentRule }: {
      pid: string; items: PreviewItem[]; currentRule: any;
    }) => {
      // 把拖拽顺序作为 custom_order + sort=custom 写进规则
      const newRule = {
        ...currentRule,
        sort: 'custom',
        custom_order: items.map((it) => it.clip_id),
      };
      return mixApi.update(pid, { rule: newRule });
    },
    onSuccess: () => {
      message.success('顺序已保存，下次生成将按此顺序');
      qc.invalidateQueries({ queryKey: ['mix'] });
    },
    onError: (e: Error) => message.error(e.message),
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
        <Button
          type="primary" ghost icon={<RobotOutlined />}
          loading={autoMut.isPending}
          onClick={() => setAutoOpen(true)}
        >
          AI 自动混排
        </Button>
        <RefreshButton queryKeys={[['mix']]} />
        <Typography.Text type="secondary">
          把多个片段按规则（风格/歌手/热度筛选 + 排序）编排，拼接成一个长视频，支持转场效果。
        </Typography.Text>
      </Space>

      {(autoJob || autoMut.isPending) && (
        <Alert
          type="info" showIcon icon={<RobotOutlined />} style={{ marginBottom: 16 }}
          message={
            autoMut.isPending
              ? 'AI 自动混排：任务提交中…'
              : `AI 自动混排中：${autoJob?.message ?? '排队中'}（${Math.round((autoJob?.progress ?? 0) * 100)}%）`
          }
        />
      )}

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
          { title: '宽高比', dataIndex: 'ratio', width: 80, render: (v) => <Tag>{v}</Tag> },
          {
            title: '规则', width: 140, render: (_, r) => {
              const rule = r.rule as any;
              const map: Record<string, string> = {
                heat_desc: '热度↓', random: '随机', title_asc: '标题↑', custom: '自定义',
              };
              return (
                <Space size={4} wrap>
                  <Tag>{map[rule?.sort] ?? rule?.sort}</Tag>
                  {rule?.transition === 'xfade' && <Tag color="blue">交叉</Tag>}
                  {rule?.transition === 'fade' && <Tag color="cyan">淡变</Tag>}
                  {rule?.transition === 'none' && <Tag>无转场</Tag>}
                  {rule?.intro_cover !== false && <Tag color="purple">封面片头</Tag>}
                </Space>
              );
            },
          },
          {
            title: '片段数', dataIndex: 'clip_count', width: 70,
            render: (v) => v ?? '-',
          },
          {
            title: '总时长', width: 90, render: (_, r) => fmtDur(r.total_duration),
          },
          { title: '状态', dataIndex: 'status', width: 90, render: (_, r) => statusTag(r.status) },
          {
            title: '创建时间', dataIndex: 'created_at', width: 150, render: (v) =>
              v ? dayjs(v).format('MM-DD HH:mm:ss') : '-',
          },
          {
            title: '操作', width: 340, render: (_, r) => (
              <Space size="small" wrap>
                <Button type="link" size="small" icon={<EyeOutlined />}
                  onClick={() => previewMut.mutate(r.id)}
                  loading={previewMut.isPending && previewMut.variables === r.id}
                >
                  预览
                </Button>
                <Button
                  type="link" size="small" icon={<PlayCircleOutlined />}
                  disabled={!r.output_path}
                  onClick={async () => {
                    const full = await mixApi.get(r.id);
                    setDetailProject(full);
                  }}
                >
                  播放
                </Button>
                <Tooltip title="在资源管理器中打开（前后端需在同一台机器）">
                  <Button
                    type="link" size="small" icon={<FolderOpenOutlined />}
                    disabled={!r.output_path}
                    onClick={async () => {
                      const full = await mixApi.get(r.id);
                      if (full.output_local_path) {
                        openPathMut.mutate({ path: full.output_local_path, select: true });
                      }
                    }}
                  >
                    文件夹
                  </Button>
                </Tooltip>
                <Button
                  type="link" size="small"
                  disabled={r.status === 'rendering' || r.status === 'queued'}
                  onClick={() => renderMut.mutate(r.id)}
                >
                  生成
                </Button>
                <Button
                  type="link" size="small"
                  icon={<ShareAltOutlined />}
                  disabled={r.status !== 'ready'}
                  onClick={() => setPublishProjectId(r.id)}
                >
                  发布
                </Button>
                <Popconfirm title="删除该项目？" onConfirm={() => delMut.mutate(r.id)}>
                  <Button type="link" danger size="small">删除</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />

      {/* 创建项目 */}
      <Modal
        title="新建混排项目"
        open={createOpen}
        onCancel={closeCreateModal}
        onOk={() => form.submit()}
        confirmLoading={createMut.isPending}
        okText="创建"
        destroyOnClose
        width={watchSort === 'custom' ? 760 : 520}
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={{
            ratio: '16:9', sort: 'heat_desc',
            transition: 'xfade', transition_duration: 0.5,
            intro_cover: true, intro_duration: 2.0,
          }}
          onFinish={(v) => {
            // 自选片段模式：本地校验已选数量与宽高比一致性
            if (v.sort === 'custom') {
              if (pickedClips.length < 2) {
                message.warning('自选片段模式：请至少选择 2 个片段');
                return;
              }
              const ratios = new Set(pickedClips.map((c) => c.ratio));
              if (ratios.size !== 1) {
                message.warning('所选片段宽高比必须一致');
                return;
              }
            }
            createMut.mutate({ ...v, custom_order: pickedClips.map((c) => c.id) });
          }}
        >
          <Form.Item label="项目名" style={{ marginBottom: 16 }}>
            <Space.Compact style={{ width: '100%' }}>
              <Form.Item name="name" noStyle rules={[{ required: true, message: '请输入项目名' }]}>
                <Input placeholder="如：热门华语 30 首，或点右侧 AI 起名" />
              </Form.Item>
              <Tooltip title="按当前规则预选片段，让 AI 根据歌单自动起名（随机混排时特别好用）">
                <Button
                  icon={<ThunderboltOutlined />}
                  loading={suggestNameMut.isPending}
                  onClick={() => suggestNameMut.mutate()}
                >
                  AI 起名
                </Button>
              </Tooltip>
            </Space.Compact>
          </Form.Item>
          <Form.Item name="ratio" label="输出宽高比">
            <Select options={[
              { value: '16:9', label: '16:9 横屏 (1920×1080)' },
              { value: '9:16', label: '9:16 竖屏 (1080×1920)' },
            ]} />
          </Form.Item>
          <Form.Item name="sort" label="排序规则">
            <Select options={[
              { value: 'heat_desc', label: '按热度降序' },
              { value: 'title_asc', label: '按标题升序' },
              { value: 'random', label: '随机' },
              { value: 'custom', label: '自选片段（手动挑选）' },
            ]} />
          </Form.Item>

          {watchSort === 'custom' && (
            <div style={{ border: '1px solid #f0f0f0', borderRadius: 8, padding: 12 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                <Input.Search
                  placeholder="搜索歌曲/歌手"
                  allowClear
                  size="small"
                  style={{ width: 220 }}
                  onSearch={(v) => { setPickKeyword(v); setPickPage(1); }}
                />
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  仅显示 {watchRatio ?? '-'} · 已就绪片段（可跨搜索/翻页勾选）
                </Typography.Text>
              </div>
              <Table<Clip>
                rowKey="id"
                size="small"
                loading={pickerQuery.isLoading}
                dataSource={pickerQuery.data?.items}
                rowSelection={{
                  selectedRowKeys: pickedClips.map((c) => c.id),
                  onChange: onPickChange,
                  preserveSelectedRowKeys: true,
                }}
                pagination={{
                  current: pickPage, pageSize: 10, total: pickerQuery.data?.total ?? 0,
                  onChange: setPickPage, size: 'small', showTotal: (t) => `共 ${t} 条`,
                }}
                columns={[
                  { title: '歌曲', ellipsis: true, render: (_, r) => r.song?.title ?? r.song_id },
                  { title: '歌手', width: 110, ellipsis: true, render: (_, r) => r.song?.artist ?? '-' },
                  {
                    title: '模式', width: 70, render: (_, r) =>
                      r.mode === 'high_chorus' ? <Tag color="orange">高潮</Tag> : <Tag>完整</Tag>,
                  },
                  {
                    title: '时长', width: 64, render: (_, r) =>
                      r.duration ? `${r.duration.toFixed(1)}s` : '-',
                  },
                ]}
              />
              <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', margin: '8px 0 4px' }}>
                已选 {pickedClips.length} 个（拖拽 ⠿ 调整顺序，顺序即最终拼接顺序）
              </Typography.Text>
              {pickedItems.length > 0 ? (
                <SortableClipList items={pickedItems} onChange={reorderPicked} onRemove={removePicked} />
              ) : (
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  在上方列表勾选片段，至少 2 个。
                </Typography.Text>
              )}
            </div>
          )}

          {watchSort !== 'custom' && (
            <Form.Item name="max_count" label="最多片段数（可空=不限）">
              <InputNumber min={1} max={200} style={{ width: '100%' }} placeholder="不限" />
            </Form.Item>
          )}
          <Space style={{ width: '100%' }} styles={{ item: { flex: 1 } }}>
            <Form.Item name="transition" label="转场效果" style={{ flex: 1 }}>
              <Select options={[
                { value: 'xfade', label: '交叉淡化（推荐）' },
                { value: 'fade', label: '淡入淡出' },
                { value: 'none', label: '无转场（最快）' },
              ]} />
            </Form.Item>
            <Form.Item name="transition_duration" label="转场时长(秒)" style={{ flex: 1 }}>
              <InputNumber min={0} max={3} step={0.1} style={{ width: '100%' }} />
            </Form.Item>
          </Space>
          <Space style={{ width: '100%' }} styles={{ item: { flex: 1 } }}>
            <Form.Item name="intro_cover" label="封面片头" valuePropName="checked" style={{ flex: 1 }} tooltip="合成时先生成封面，作为最终视频前 N 秒片头（封面静态展示+淡出，首段音频淡入）">
              <Switch checkedChildren="开" unCheckedChildren="关" />
            </Form.Item>
            <Form.Item name="intro_duration" label="片头时长(秒)" style={{ flex: 1 }}>
              <InputNumber min={0.5} max={10} step={0.5} style={{ width: '100%' }} />
            </Form.Item>
          </Space>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {watchSort === 'custom'
              ? 'ℹ️ 自选模式：手动挑选片段并拖拽排序，不按热度/随机自动选片，也不受数量上限限制。'
              : 'ℹ️ 仅选取「已就绪」且宽高比匹配的片段。每首歌最多取一个片段。'}
          </Typography.Text>
        </Form>
      </Modal>

      {/* AI 自动混排 */}
      <Modal
        title="AI 自动混排"
        open={autoOpen}
        onCancel={() => setAutoOpen(false)}
        onOk={() => autoForm.submit()}
        confirmLoading={autoMut.isPending}
        okText="开始"
        destroyOnClose
        width={520}
      >
        <Form
          form={autoForm}
          layout="vertical"
          initialValues={{ count: 10, ratio: '16:9', auto_render: true }}
          onFinish={(v) =>
            autoMut.mutate({
              count: v.count,
              prompt: v.prompt?.trim() || undefined,
              ratio: v.ratio,
              auto_render: v.auto_render ?? true,
            })
          }
        >
          <Form.Item
            name="count"
            label="要选几首歌"
            rules={[{ required: true, message: '请填写数量' }]}
          >
            <InputNumber min={2} max={100} style={{ width: '100%' }} placeholder="如：10" />
          </Form.Item>
          <Form.Item
            name="prompt"
            label="需求描述（选填）"
            extra="留空则由 AI 兼顾风格多样性和热度自由编排"
          >
            <Input.TextArea
              rows={3}
              maxLength={500}
              showCount
              placeholder="想听什么样的歌单？如：适合深夜开车听的日语 city pop，节奏舒缓；或「90 后回忆杀华语金曲」"
            />
          </Form.Item>
          <Form.Item name="ratio" label="输出宽高比">
            <Select options={[
              { value: '16:9', label: '16:9 横屏 (1920×1080)' },
              { value: '9:16', label: '9:16 竖屏 (1080×1920)' },
            ]} />
          </Form.Item>
          <Form.Item
            name="auto_render"
            label="选好后自动合成"
            valuePropName="checked"
            tooltip="关闭则只创建项目（含 AI 标题/简介/标签），稍后在列表里手动点「生成」"
          >
            <Switch checkedChildren="开" unCheckedChildren="关" />
          </Form.Item>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            ℹ️ AI 会从本地曲库（所选宽高比的已就绪片段）里挑歌并编排顺序，同时生成项目名和发布文案；
            封面在合成时自动生成。全程 1~3 分钟，可关闭弹窗稍后来看。
          </Typography.Text>
        </Form>
      </Modal>

      {/* 选片预览（可拖拽排序） */}
      <Modal
        title={`选片预览 - ${previewData?.count ?? 0} 个片段（可拖拽调整顺序）`}
        open={!!previewData}
        onCancel={() => { setPreviewData(null); setEditableItems(null); }}
        width={680}
        footer={
          previewData && editableItems && editableItems.length > 0 ? [
            <Typography.Text key="hint" type="secondary" style={{ fontSize: 12 }}>
              拖拽 ⠿ 调整顺序，保存后下次生成将按此顺序
            </Typography.Text>,
            <Button key="cancel" onClick={() => { setPreviewData(null); setEditableItems(null); }}>
              关闭
            </Button>,
            <Button
              key="save" type="primary"
              loading={saveOrderMut.isPending}
              disabled={!previewPid}
              onClick={() => {
                if (!previewPid) return;
                // 找到当前项目的规则
                const proj = data?.items.find((p) => p.id === previewPid);
                saveOrderMut.mutate({
                  pid: previewPid,
                  items: editableItems,
                  currentRule: proj?.rule ?? {},
                });
              }}
            >
              保存顺序
            </Button>,
          ] : null
        }
      >
        {previewData && (
          <>
            <Typography.Paragraph>
              预计总时长：<strong>{fmtDur(previewData.total_duration)}</strong>
              {previewData.transition && previewData.transition !== 'none' && (
                <span>（含 {previewData.transition} 转场，每个 {previewData.transition_duration}s 重叠）</span>
              )}
            </Typography.Paragraph>
            {previewData.items.length === 0 ? (
              <Typography.Text type="secondary">
                没有匹配的已就绪片段。请先在「曲库」导入歌曲并在「片段」合成（宽高比需一致）。
              </Typography.Text>
            ) : editableItems ? (
              <SortableClipList
                items={editableItems}
                onChange={setEditableItems}
              />
            ) : null}
          </>
        )}
      </Modal>

      {/* 结果预览抽屉 */}
      <Drawer
        title={detailProject ? `预览 - ${detailProject.name}` : ''}
        open={!!detailProject}
        onClose={() => setDetailProject(null)}
        width={detailProject?.ratio === '9:16' ? 420 : 860}
        extra={
          detailProject?.output_path && (
            <Space size="small">
              {detailProject.output_local_path && (
                <>
                  <Tooltip title="在文件夹中选中文件">
                    <Button
                      icon={<FolderOpenOutlined />}
                      onClick={() => openPathMut.mutate({
                        path: detailProject.output_local_path!,
                        select: true,
                      })}
                      loading={openPathMut.isPending}
                    >
                      打开文件夹
                    </Button>
                  </Tooltip>
                  <Tooltip title="复制本地路径到剪贴板">
                    <Button
                      icon={<CopyOutlined />}
                      onClick={() => copyPath(detailProject.output_local_path!)}
                    >
                      复制路径
                    </Button>
                  </Tooltip>
                </>
              )}
              <Button icon={<DownloadOutlined />}
                href={`${mediaUrl(detailProject.output_path)}&download=true`}
              >
                下载
              </Button>
            </Space>
          )
        }
      >
        {detailProject?.output_path && (
          <video
            src={mediaUrl(detailProject.output_path) ?? ''}
            controls autoPlay
            style={{ width: '100%', borderRadius: 8, background: '#000', maxHeight: '70vh' }}
          />
        )}
        {detailProject && (
          <div style={{ marginTop: 16 }}>
            <Typography.Paragraph>
              <strong>{detailProject.name}</strong>
            </Typography.Paragraph>
            <Typography.Text type="secondary">
              {detailProject.ratio} · {detailProject.clip_count} 个片段 ·{' '}
              {fmtDur(detailProject.total_duration)}
            </Typography.Text>
            {detailProject.created_at && (
              <Typography.Text type="secondary" style={{ display: 'block', fontSize: 12 }}>
                创建于 {dayjs(detailProject.created_at).format('YYYY-MM-DD HH:mm:ss')}
              </Typography.Text>
            )}
            {detailProject.output_local_path && (
              <div style={{
                marginTop: 12,
                padding: '8px 12px',
                background: '#f5f5f5',
                borderRadius: 6,
                fontSize: 12,
                fontFamily: 'monospace',
                wordBreak: 'break-all',
                color: '#666',
              }}>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  📁 本地路径：
                </Typography.Text>
                <br />
                {detailProject.output_local_path}
              </div>
            )}
            {detailProject.output_local_path && (
              <Typography.Paragraph
                type="secondary"
                style={{ marginTop: 8, fontSize: 12 }}
              >
                💡 若浏览器播放卡顿，可点击「打开文件夹」直接用本地播放器打开，省去下载。
              </Typography.Paragraph>
            )}
          </div>
        )}
      </Drawer>

      {/* 发布信息抽屉 */}
      <PublishDrawer
        projectId={publishProjectId}
        onClose={() => setPublishProjectId(null)}
      />
    </div>
  );
}
