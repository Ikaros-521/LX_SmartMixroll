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
  Switch,
  Table,
  Tag,
  Typography,
  Tooltip,
  App,
} from 'antd';
import {
  DownloadOutlined, PlayCircleOutlined, EyeOutlined, ShareAltOutlined,
  FolderOpenOutlined, CopyOutlined,
} from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { mixApi, type PreviewResult, type PreviewItem } from '@/api/mix';
import { RefreshButton } from '@/components/RefreshButton';
import { systemApi } from '@/api/system';
import { useJobsStore } from '@/stores/jobsStore';
import SortableClipList from '@/components/SortableClipList';
import PublishDrawer from '@/components/PublishDrawer';
import type { MixProject, MixRule } from '@/types';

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
    }) =>
      mixApi.create({
        name: v.name,
        ratio: v.ratio,
        rule: {
          filter: { ratio: v.ratio },
          sort: v.sort as any,
          max_count: v.max_count ?? null,
          transition: v.transition,
          transition_duration: v.transition_duration,
          intro_cover: v.intro_cover ?? true,
          intro_duration: v.intro_duration ?? 2.0,
        } as MixRule,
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
        <RefreshButton queryKeys={[['mix']]} />
        <Typography.Text type="secondary">
          把多个片段按规则（风格/歌手/热度筛选 + 排序）编排，拼接成一个长视频，支持转场效果。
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
        onCancel={() => setCreateOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={createMut.isPending}
        okText="创建"
        destroyOnClose
        width={520}
      >
        <Form
          form={form}
          layout="vertical"
          onFinish={(v) => createMut.mutate(v)}
          initialValues={{
            ratio: '16:9', sort: 'heat_desc',
            transition: 'xfade', transition_duration: 0.5,
            intro_cover: true, intro_duration: 2.0,
          }}
        >
          <Form.Item name="name" label="项目名" rules={[{ required: true, message: '请输入项目名' }]}>
            <Input placeholder="如：热门华语 30 首" />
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
            ]} />
          </Form.Item>
          <Form.Item name="max_count" label="最多片段数（可空=不限）">
            <InputNumber min={1} max={200} style={{ width: '100%' }} placeholder="不限" />
          </Form.Item>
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
            ℹ️ 仅选取「已就绪」且宽高比匹配的片段。每首歌最多取一个片段。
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
