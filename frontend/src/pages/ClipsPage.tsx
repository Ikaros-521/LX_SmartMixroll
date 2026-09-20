import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import dayjs from 'dayjs';
import {
  Button,
  Drawer,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Progress,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
  Upload,
  App,
} from 'antd';
import type { UploadFile } from 'antd';
import {
  DownloadOutlined,
  PlayCircleOutlined,
  MergeCellsOutlined,
  FolderOpenOutlined,
  ImportOutlined,
  InboxOutlined,
} from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { clipsApi } from '@/api/clips';
import type { ClipImportResult } from '@/api/clips';
import { RefreshButton } from '@/components/RefreshButton';
import { songsApi } from '@/api/songs';
import { templatesApi } from '@/api/templates';
import { mixApi } from '@/api/mix';
import { systemApi } from '@/api/system';
import { useJobsStore } from '@/stores/jobsStore';
import type { Clip } from '@/types';

// 媒体文件 URL 构造（后端 /api/v1/media/file）
function mediaUrl(path: string | null | undefined): string | null {
  if (!path) return null;
  return '/api/v1/media/file?path=' + encodeURIComponent(path);
}

export default function ClipsPage() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const [page, setPage] = useState(1);
  const [ratio, setRatio] = useState<string>();
  const [keyword, setKeyword] = useState<string>();
  const [renderOpen, setRenderOpen] = useState(false);
  const [form] = Form.useForm();
  const [mixForm] = Form.useForm();
  const [previewClip, setPreviewClip] = useState<Clip | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [mixOpen, setMixOpen] = useState(false);
  // 本地视频导入
  const [importOpen, setImportOpen] = useState(false);
  const [importTab, setImportTab] = useState<'upload' | 'path'>('upload');
  const [uploadFiles, setUploadFiles] = useState<UploadFile[]>([]);
  const [importArtist, setImportArtist] = useState('');
  const [importPaths, setImportPaths] = useState('');
  const [uploadPercent, setUploadPercent] = useState(0);
  const jobs = useJobsStore((s) => s.jobs);

  const { data, isLoading } = useQuery({
    queryKey: ['clips', page, ratio, keyword],
    queryFn: () => clipsApi.list({ page, page_size: 20, ratio, keyword }),
    // 有渲染中任务时自动刷新
    refetchInterval: (q) => {
      const hasRendering = (q.state.data?.items ?? []).some(
        (c) => c.status === 'rendering' || c.status === 'pending'
      );
      return hasRendering ? 2000 : false;
    },
  });

  // 已见片段缓存：搜索/翻页后 dataSource 会整体替换，
  // 勾选校验（ratio 一致、ready）不能只依赖当前页数据
  const clipCache = useRef(new Map<string, Clip>());
  useEffect(() => {
    for (const c of data?.items ?? []) clipCache.current.set(c.id, c);
  }, [data]);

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
      ratio: '16:9' | '9:16';
      mode: 'full' | 'high_chorus';
      template_id?: string;
    }) => clipsApi.render({ ...v }),
    onSuccess: (res) => {
      // action: created_new / replaced / reused_ready / reused_busy
      if (res.action === 'reused_busy' || res.action === 'reused_ready') {
        message.info(res.message || '该规格已有进行中的合成任务');
      } else if (res.action === 'replaced') {
        message.success('已删除旧视频并重新提交合成');
      } else {
        message.success(`已提交合成任务: ${res.job_id?.slice(0, 8) ?? ''}…`);
      }
      setRenderOpen(false);
      form.resetFields();
      qc.invalidateQueries({ queryKey: ['clips'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  // 监听表单值，检测所选规格是否已有 ready 片段（提示将删除旧视频重做）
  const watchSong = Form.useWatch('song_id', form);
  const watchRatio = Form.useWatch('ratio', form);
  const watchMode = Form.useWatch('mode', form);
  const existingClip = useQuery({
    queryKey: ['clips', 'render-check', watchSong, watchRatio, watchMode],
    queryFn: () =>
      clipsApi.list({
        song_id: watchSong,
        ratio: watchRatio,
        status: 'ready',
        page_size: 10,
      }),
    enabled: !!watchSong && renderOpen,
  });
  const existingReady = (existingClip.data?.items ?? []).find(
    (c) => c.mode === watchMode,
  );

  const delMut = useMutation({
    mutationFn: (id: string) => clipsApi.remove(id),
    onSuccess: (_res, id) => {
      clipCache.current.delete(id);
      setSelectedIds((prev) => prev.filter((x) => x !== id));
      qc.invalidateQueries({ queryKey: ['clips'] });
    },
  });

  const openPathMut = useMutation({
    mutationFn: ({ path, select }: { path: string; select?: boolean }) =>
      systemApi.openPath({ path, select_in_folder: select }),
    onError: (e: Error) => message.error(e.message),
  });

  const batchDelMut = useMutation({
    mutationFn: (ids: string[]) => clipsApi.removeBatch(ids),
    onSuccess: (res) => {
      message.success(res.message);
      setSelectedIds([]);
      qc.invalidateQueries({ queryKey: ['clips'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  // 展示导入结果：成功 N 条 + 跳过原因
  const showImportResult = (res: ClipImportResult) => {
    if (res.total > 0) message.success(`成功导入 ${res.total} 个片段`);
    if (res.skipped.length > 0) {
      message.warning(
        res.skipped.map((s) => `${s.filename}：${s.reason}`).join('；'),
        6,
      );
    }
  };

  const resetImport = () => {
    setUploadFiles([]);
    setImportArtist('');
    setImportPaths('');
    setUploadPercent(0);
    setImportOpen(false);
    qc.invalidateQueries({ queryKey: ['clips'] });
  };

  const importUploadMut = useMutation({
    mutationFn: () => {
      const files = uploadFiles
        .map((f) => f.originFileObj as File | undefined)
        .filter((f): f is File => !!f);
      setUploadPercent(0);
      return clipsApi.importUpload(files, importArtist || undefined, setUploadPercent);
    },
    onSuccess: (res) => {
      showImportResult(res);
      resetImport();
    },
    onError: (e: Error) => message.error(e.message),
  });

  const importLocalMut = useMutation({
    mutationFn: () => {
      const paths = importPaths
        .split(/\r?\n/)
        .map((p) => p.trim().replace(/^["']|["']$/g, ''))
        .filter(Boolean);
      return clipsApi.importLocal(paths, importArtist || undefined);
    },
    onSuccess: (res) => {
      showImportResult(res);
      resetImport();
    },
    onError: (e: Error) => message.error(e.message),
  });

  const importPending = importUploadMut.isPending || importLocalMut.isPending;

  // 选中片段的 ratio 一致性检查（混排要求所有片段宽高比一致）
  // 从缓存按勾选顺序取，保证搜索/翻页后校验依然有效
  const selectedClips = selectedIds
    .map((id) => clipCache.current.get(id))
    .filter((c): c is Clip => !!c);
  const selectedRatios = new Set(selectedClips.map((c) => c.ratio));
  const selectedRatioReady =
    selectedIds.length >= 2 &&
    selectedRatios.size === 1 &&
    selectedClips.every((c) => c.status === 'ready');
  const selectedRatio = selectedRatios.size === 1 ? [...selectedRatios][0] : undefined;

  // 自定义混排：用选中的 clip_ids 创建 sort=custom 的混排项目
  const createMixMut = useMutation({
    mutationFn: (v: { name: string; transition: 'none' | 'fade' | 'xfade'; transition_duration: number }) =>
      mixApi.create({
        name: v.name,
        ratio: selectedRatio as '16:9' | '9:16',
        rule: {
          filter: {},
          sort: 'custom',
          custom_order: selectedIds,
          transition: v.transition,
          transition_duration: v.transition_duration,
        },
      }),
    onSuccess: () => {
      message.success('已创建混排项目，可在「混排」页生成视频');
      setMixOpen(false);
      setSelectedIds([]);
      mixForm.resetFields();
      qc.invalidateQueries({ queryKey: ['mix'] });
      navigate('/mix');
    },
    onError: (e: Error) => message.error(e.message),
  });

  // 任务进度映射到 clip 状态（SSE 推送）
  const clipStatus = (c: Clip) => {
    // 同歌曲的 running render 任务表示该 clip 在合成
    const hasRunningJob = Object.values(jobs).some(
      (j) => j.type === 'render_clip' && (j.status === 'running' || j.status === 'pending')
    );
    let status = c.status;
    if (c.status === 'pending' && hasRunningJob) status = 'rendering';

    const map: Record<string, string> = {
      pending: 'default', rendering: 'processing', ready: 'success', error: 'error',
    };
    const label: Record<string, string> = {
      pending: '排队', rendering: '合成中', ready: '就绪', error: '错误',
    };
    return <Tag color={map[status]}>{label[status] ?? status}</Tag>;
  };

  return (
    <div>
      <Space className="page-toolbar" wrap>
        <Input.Search
          placeholder="歌曲/歌手关键词"
          allowClear
          onSearch={(v) => { setKeyword(v); setPage(1); }}
          style={{ width: 200 }}
        />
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
        <Button icon={<ImportOutlined />} onClick={() => { setImportOpen(true); setImportTab('upload'); }}>
          导入本地视频
        </Button>
        <RefreshButton queryKeys={[['clips']]} />
        <Popconfirm
          title={`确认删除选中的 ${selectedIds.length} 个片段？`}
          onConfirm={() => batchDelMut.mutate(selectedIds)}
          okText="确认删除"
          cancelText="取消"
          disabled={selectedIds.length === 0}
        >
          <Button
            danger
            disabled={selectedIds.length === 0}
            loading={batchDelMut.isPending}
          >
            批量删除{selectedIds.length > 0 && ` (${selectedIds.length})`}
          </Button>
        </Popconfirm>
        <Tooltip
          title={
            selectedIds.length < 2
              ? '至少选择 2 个片段'
              : !selectedRatioReady
                ? '所选片段必须是「就绪」状态且宽高比一致'
                : '用选中的片段创建一个自定义混排项目'
          }
        >
          <Button
            icon={<MergeCellsOutlined />}
            disabled={!selectedRatioReady}
            onClick={() => {
              mixForm.setFieldsValue({
                name: '',
                transition: 'xfade',
                transition_duration: 0.5,
              });
              setMixOpen(true);
            }}
          >
            加入混排{selectedIds.length > 0 && ` (${selectedIds.length})`}
          </Button>
        </Tooltip>
        {selectedIds.length > 0 && (
          <Button size="small" onClick={() => setSelectedIds([])}>
            清空选择
          </Button>
        )}
        <Typography.Text type="secondary">
          合成流程：选歌曲 → 选宽高比/模式 → 提交 → 后台 FFmpeg 合成（含歌词字幕、标题、进度条）
        </Typography.Text>
      </Space>

      <Table<Clip>
        rowKey="id"
        loading={isLoading}
        dataSource={data?.items}
        rowSelection={{
          selectedRowKeys: selectedIds,
          onChange: (keys) => setSelectedIds(keys as string[]),
          // 搜索/翻页后 dataSource 整体替换，保留不在当前结果里的勾选
          preserveSelectedRowKeys: true,
        }}
        pagination={{
          current: page, pageSize: 20, total: data?.total ?? 0,
          onChange: setPage, showTotal: (t) => `共 ${t} 条`,
        }}
        columns={[
          {
            title: '预览', width: 100, render: (_, r) =>
              r.thumbnail_path ? (
                <img
                  src={mediaUrl(r.thumbnail_path) ?? ''}
                  alt=""
                  style={{ width: 80, borderRadius: 4, cursor: 'pointer' }}
                  onClick={() => r.status === 'ready' && setPreviewClip(r)}
                />
              ) : (
                <span style={{ color: '#ccc' }}>无</span>
              ),
          },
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
          { title: '状态', width: 100, render: (_, r) => clipStatus(r) },
          {
            title: '创建时间', dataIndex: 'created_at', width: 150, render: (v) =>
              v ? dayjs(v).format('MM-DD HH:mm:ss') : '-',
          },
          {
            title: '操作', width: 200, render: (_, r) => (
              <Space size="small">
                <Tooltip title="预览播放">
                  <Button
                    type="link" size="small"
                    icon={<PlayCircleOutlined />}
                    disabled={r.status !== 'ready'}
                    onClick={() => setPreviewClip(r)}
                  />
                </Tooltip>
                <Tooltip title="在资源管理器中打开视频文件">
                  <Button
                    type="link" size="small"
                    icon={<FolderOpenOutlined />}
                    disabled={r.status !== 'ready' || !r.path}
                    onClick={() => openPathMut.mutate({ path: r.path!, select: true })}
                  />
                </Tooltip>
                <Tooltip title="下载">
                  <Button
                    type="link" size="small"
                    icon={<DownloadOutlined />}
                    disabled={r.status !== 'ready' || !r.path}
                    href={r.path ? `${mediaUrl(r.path)}&download=true` : undefined}
                  />
                </Tooltip>
                <Popconfirm title="删除该片段？" onConfirm={() => delMut.mutate(r.id)}>
                  <Button type="link" danger size="small">删除</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />

      {/* 合成表单 */}
      <Modal
        title="合成单首音乐视频"
        open={renderOpen}
        onCancel={() => setRenderOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={renderMut.isPending}
        okText="提交合成"
        destroyOnClose
        width={520}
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
                label: `${s.title} - ${s.artist ?? '未知'}${s.lrc_path ? ' 🎵' : ''}`,
              }))}
              showSearch
              optionFilterProp="label"
            />
          </Form.Item>
          <Form.Item name="template_id" label="模板">
            <Select
              placeholder="默认模板（日语歌词自动切日语字体）"
              loading={templatesList.isLoading}
              allowClear
              options={(templatesList.data ?? []).map((t) => ({
                value: t.id,
                label: t.is_default ? `${t.name}（默认）` : t.name,
              }))}
            />
          </Form.Item>
          <Space style={{ width: '100%' }} styles={{ item: { flex: 1 } }}>
            <Form.Item name="ratio" label="宽高比" style={{ flex: 1 }}>
              <Select
                options={[
                  { value: '16:9', label: '16:9 横屏 (1920×1080)' },
                  { value: '9:16', label: '9:16 竖屏 (1080×1920)' },
                ]}
              />
            </Form.Item>
            <Form.Item name="mode" label="播放模式" style={{ flex: 1 }}>
              <Select
                options={[
                  { value: 'full', label: '完整播放' },
                  { value: 'high_chorus', label: '截取高潮' },
                ]}
              />
            </Form.Item>
          </Space>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            ℹ️ 歌曲名带 🎵 表示已关联歌词。合成包含：背景循环 + 逐行歌词字幕 + 标题 + 进度条。
          </Typography.Text>
          {existingReady && (
            <Typography.Text type="warning" style={{ fontSize: 12, display: 'block', marginTop: 8 }}>
              ⚠️ 该歌曲该尺寸已有合成视频，提交后将<strong>删除旧视频</strong>并重新合成。
            </Typography.Text>
          )}
        </Form>
      </Modal>

      {/* 自定义混排项目（用选中的 clip 创建） */}
      <Modal
        title="加入混排"
        open={mixOpen}
        onCancel={() => setMixOpen(false)}
        onOk={() => mixForm.submit()}
        confirmLoading={createMixMut.isPending}
        okText="创建并前往混排页"
        destroyOnClose
        width={480}
      >
        <Form
          form={mixForm}
          layout="vertical"
          onFinish={(v) => createMixMut.mutate(v)}
        >
          <Typography.Paragraph>
            将用选中的 <strong>{selectedIds.length}</strong> 个片段创建混排项目
            {selectedRatio && <>（宽高比 <Tag>{selectedRatio}</Tag>）</>}，
            片段顺序为勾选顺序，创建后可在「混排」页预览中拖拽调整。
          </Typography.Paragraph>
          <Form.Item
            name="name"
            label="项目名"
            rules={[{ required: true, message: '请输入项目名' }]}
          >
            <Input placeholder="例如：深夜emo音乐合集" maxLength={40} />
          </Form.Item>
          <Space style={{ width: '100%' }} styles={{ item: { flex: 1 } }}>
            <Form.Item name="transition" label="转场" style={{ flex: 1 }}>
              <Select
                options={[
                  { value: 'xfade', label: '交叉淡化（推荐）' },
                  { value: 'fade', label: '淡入淡出' },
                  { value: 'none', label: '无转场（直接拼接）' },
                ]}
              />
            </Form.Item>
            <Form.Item name="transition_duration" label="转场时长(秒)" style={{ flex: 1 }}>
              <InputNumber min={0} max={3} step={0.1} style={{ width: '100%' }} />
            </Form.Item>
          </Space>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            创建后可在「混排」页点击「生成」合成视频，再「一键生成」发布信息和封面。
          </Typography.Text>
        </Form>
      </Modal>

      {/* 导入本地视频：拖拽上传 / 路径导入 两个 Tab */}
      <Modal
        title="导入本地视频为片段"
        open={importOpen}
        onCancel={() => !importPending && setImportOpen(false)}
        onOk={() => (importTab === 'upload' ? importUploadMut.mutate() : importLocalMut.mutate())}
        confirmLoading={importPending}
        okText={importTab === 'upload' ? '上传导入' : '导入'}
        okButtonProps={{
          disabled:
            importTab === 'upload'
              ? uploadFiles.length === 0
              : !importPaths.trim(),
        }}
        width={560}
        destroyOnClose
      >
        <Tabs
          activeKey={importTab}
          onChange={(k) => setImportTab(k as 'upload' | 'path')}
          items={[
            {
              key: 'upload',
              label: '拖拽上传（多文件）',
              children: (
                <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                  <Upload.Dragger
                    multiple
                    fileList={uploadFiles}
                    beforeUpload={() => false /* 阻止自动上传，由确认按钮触发 */}
                    onChange={({ fileList: fl }) => setUploadFiles(fl)}
                    onRemove={(f) => {
                      setUploadFiles((prev) => prev.filter((i) => i.uid !== f.uid));
                    }}
                    accept=".mp4,.mkv,.mov,.webm,.avi,.m4v,.flv"
                  >
                    <p className="ant-upload-drag-icon">
                      <InboxOutlined />
                    </p>
                    <p className="ant-upload-text">点击或拖拽视频到此区域上传</p>
                    <p className="ant-upload-hint">
                      支持多文件批量导入，mp4 / mkv / mov / webm 等常见格式
                    </p>
                  </Upload.Dragger>
                  {importUploadMut.isPending && uploadPercent > 0 && uploadPercent < 100 && (
                    <Progress percent={uploadPercent} size="small" />
                  )}
                  <div>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      歌手署名（可空，应用于本次导入的全部片段）
                    </Typography.Text>
                    <Input
                      placeholder="如 VTuber 名 / 频道名"
                      value={importArtist}
                      onChange={(e) => setImportArtist(e.target.value)}
                    />
                  </div>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    ℹ️ 视频将以「就绪」状态直接进入片段列表（片段名取文件名），
                    宽高比按分辨率自动识别，可直接预览、下载或加入混排；
                    文件会复制到 data/clips。
                  </Typography.Text>
                </Space>
              ),
            },
            {
              key: 'path',
              label: '路径导入',
              children: (
                <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                  <div>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      视频路径（每行一个，支持批量）
                    </Typography.Text>
                    <Input.TextArea
                      rows={4}
                      placeholder={'完整路径，如 D:/videos/live1.mp4\nD:/videos/live2.mp4'}
                      value={importPaths}
                      onChange={(e) => setImportPaths(e.target.value)}
                    />
                  </div>
                  <div>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      歌手署名（可空，应用于本次导入的全部片段）
                    </Typography.Text>
                    <Input
                      placeholder="如 VTuber 名 / 频道名"
                      value={importArtist}
                      onChange={(e) => setImportArtist(e.target.value)}
                    />
                  </div>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    ℹ️ 适用于后端服务可直接访问的文件（复制到 data/clips，不动源文件）。
                    大文件建议用此方式，免去上传等待。
                  </Typography.Text>
                </Space>
              ),
            },
          ]}
        />
      </Modal>

      {/* 预览抽屉 */}
      <Drawer
        title={previewClip ? `预览 - ${previewClip.song?.title ?? ''}` : ''}
        open={!!previewClip}
        onClose={() => setPreviewClip(null)}
        width={previewClip?.ratio === '9:16' ? 420 : 860}
        extra={
          previewClip?.path && (
            <Space size="small">
              <Tooltip title="在资源管理器中选中文件">
                <Button
                  icon={<FolderOpenOutlined />}
                  onClick={() => openPathMut.mutate({ path: previewClip.path!, select: true })}
                  loading={openPathMut.isPending}
                >
                  打开文件夹
                </Button>
              </Tooltip>
              <Button
                icon={<DownloadOutlined />}
                href={`${mediaUrl(previewClip.path)}&download=true`}
              >
                下载
              </Button>
            </Space>
          )
        }
      >
        {previewClip?.path && (
          <video
            src={mediaUrl(previewClip.path) ?? ''}
            controls
            autoPlay
            style={{
              width: '100%',
              borderRadius: 8,
              background: '#000',
              maxHeight: previewClip.ratio === '9:16' ? 600 : '70vh',
              display: 'block',
              margin: '0 auto',
            }}
          />
        )}
        {previewClip && (
          <div style={{ marginTop: 16 }}>
            <Typography.Paragraph>
              <strong>{previewClip.song?.title}</strong>
              {previewClip.song?.artist && ` - ${previewClip.song.artist}`}
            </Typography.Paragraph>
            <Typography.Text type="secondary">
              {previewClip.ratio} · {previewClip.width}×{previewClip.height} ·{' '}
              {previewClip.duration?.toFixed(1)}s · {previewClip.mode === 'high_chorus' ? '高潮截取' : '完整播放'}
            </Typography.Text>
            {previewClip.created_at && (
              <Typography.Text type="secondary" style={{ display: 'block', fontSize: 12 }}>
                创建于 {dayjs(previewClip.created_at).format('YYYY-MM-DD HH:mm:ss')}
              </Typography.Text>
            )}
          </div>
        )}
      </Drawer>
    </div>
  );
}
