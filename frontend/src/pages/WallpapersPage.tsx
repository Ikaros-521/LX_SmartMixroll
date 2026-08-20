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
  Tabs,
  Tag,
  Tooltip,
  Typography,
  Upload,
  App,
} from 'antd';
import { EditOutlined, InboxOutlined, FolderOpenOutlined } from '@ant-design/icons';
import type { UploadFile } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { wallpapersApi } from '@/api/wallpapers';
import { RefreshButton } from '@/components/RefreshButton';
import { systemApi } from '@/api/system';
import { useJobsStore } from '@/stores/jobsStore';
import type { Wallpaper, MaterialMeta } from '@/types';

function mediaUrl(path: string | null | undefined): string | null {
  if (!path) return null;
  return '/api/v1/media/file?path=' + encodeURIComponent(path);
}

const VIDEO_EXT = ['.mp4', '.mkv', '.mov', '.webm', '.avi'];

export default function WallpapersPage() {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [filters, setFilters] = useState<{ keyword?: string; source?: string; status?: string }>({});
  const [page, setPage] = useState(1);

  // 搜索弹窗（两阶段：输入关键词 + 类型 → 勾选结果 → 下载）
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchStep, setSearchStep] = useState<'input' | 'results'>('input');
  const [searchKw, setSearchKw] = useState('');
  const [searchSource, setSearchSource] = useState<'pixabay' | 'pexels'>('pixabay');
  const [searchMediaType, setSearchMediaType] = useState<'image' | 'video'>('image');
  const [searchOrientation, setSearchOrientation] =
    useState<'all' | 'horizontal' | 'vertical'>('all');
  const [searchResults, setSearchResults] = useState<MaterialMeta[]>([]);
  const [selectedMetaKeys, setSelectedMetaKeys] = useState<string[]>([]);
  const [searchPreviewLoading, setSearchPreviewLoading] = useState(false);

  const [importOpen, setImportOpen] = useState(false);
  const [importTab, setImportTab] = useState<'upload' | 'path'>('upload');
  const [importPath, setImportPath] = useState('');
  const [importTheme, setImportTheme] = useState('');
  // 拖拽上传：fileList 受控
  const [uploadFiles, setUploadFiles] = useState<UploadFile[]>([]);
  const [uploadTheme, setUploadTheme] = useState('');

  const [preview, setPreview] = useState<Wallpaper | null>(null);

  const [selectedWallpaperIds, setSelectedWallpaperIds] = useState<string[]>([]);

  // 编辑素材元数据（标签/主题/分辨率/时长）
  const [editOpen, setEditOpen] = useState(false);
  const [editForm] = Form.useForm();
  const [editingId, setEditingId] = useState<string | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ['wallpapers', filters, page],
    queryFn: () => wallpapersApi.list({ ...filters, page, page_size: 20 }),
    // 有下载任务运行时定期刷新（让下载完成的素材自动出现）
    refetchInterval: () => {
      const jobs = useJobsStore.getState().jobs;
      const hasActive = Object.values(jobs).some(
        (j) =>
          j.type === 'download_wallpapers' &&
          (j.status === 'running' || j.status === 'pending')
      );
      return hasActive ? 3000 : false;
    },
  });

  const handleSearchPreview = async () => {
    if (!searchKw.trim()) {
      message.warning('请输入搜索关键词');
      return;
    }
    setSearchPreviewLoading(true);
    try {
      const res = await wallpapersApi.searchPreview(
        searchKw,
        searchSource,
        searchMediaType,
        24,
        searchMediaType === 'image' ? searchOrientation : undefined
      );
      if (res.materials.length === 0) {
        message.info('未搜索到结果，请尝试其他关键词或类型');
        return;
      }
      setSearchResults(res.materials);
      setSelectedMetaKeys([]);
      setSearchStep('results');
      message.success(`搜索到 ${res.total} 个素材，请勾选要下载的`);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setSearchPreviewLoading(false);
    }
  };

  const downloadBatchMut = useMutation({
    mutationFn: () => {
      const selected = searchResults.filter((m) =>
        selectedMetaKeys.includes(`${m.source}:${m.source_id}`)
      );
      return wallpapersApi.downloadBatch(selected);
    },
    onSuccess: (res) => {
      message.success(`已提交下载任务: ${res.job_id.slice(0, 8)}…，完成后自动显示`);
      closeSearch();
    },
    onError: (e: Error) => message.error(e.message),
  });

  const closeSearch = () => {
    setSearchOpen(false);
    setSearchStep('input');
    setSearchKw('');
    setSearchResults([]);
    setSelectedMetaKeys([]);
  };

  const importMut = useMutation({
    mutationFn: () =>
      wallpapersApi.importLocal({
        file_path: importPath,
        theme: importTheme || undefined,
        copy: true,
      }),
    onSuccess: () => {
      message.success('导入成功');
      setImportOpen(false);
      setImportPath('');
      setImportTheme('');
      qc.invalidateQueries({ queryKey: ['wallpapers'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const uploadMut = useMutation({
    mutationFn: () => {
      const files = uploadFiles
        .map((f) => f.originFileObj as File | undefined)
        .filter((f): f is File => !!f);
      return wallpapersApi.upload(files, uploadTheme || undefined);
    },
    onSuccess: (res) => {
      const skippedNote =
        res.skipped.length > 0 ? `，跳过 ${res.skipped.length} 个（格式不支持或保存失败）` : '';
      message.success(`成功导入 ${res.total} 个素材${skippedNote}`);
      setImportOpen(false);
      setUploadFiles([]);
      setUploadTheme('');
      qc.invalidateQueries({ queryKey: ['wallpapers'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const delMut = useMutation({
    mutationFn: (id: string) => wallpapersApi.remove(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['wallpapers'] }),
  });

  const openPathMut = useMutation({
    mutationFn: ({ path, select }: { path: string; select?: boolean }) =>
      systemApi.openPath({ path, select_in_folder: select }),
    onError: (e: Error) => message.error(e.message),
  });

  const openEdit = (w: Wallpaper) => {
    setEditingId(w.id);
    editForm.setFieldsValue({
      theme: w.theme ?? undefined,
      tags: w.tags ?? [],
      width: w.width ?? undefined,
      height: w.height ?? undefined,
      duration: w.duration ?? undefined,
    });
    setEditOpen(true);
  };

  const editMut = useMutation({
    mutationFn: (v: {
      theme?: string;
      tags?: string[];
      width?: number;
      height?: number;
      duration?: number;
    }) => wallpapersApi.update(editingId!, v),
    onSuccess: () => {
      message.success('已保存');
      setEditOpen(false);
      setEditingId(null);
      qc.invalidateQueries({ queryKey: ['wallpapers'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const batchDelMut = useMutation({
    mutationFn: (ids: string[]) => wallpapersApi.removeBatch(ids),
    onSuccess: (res) => {
      message.success(res.message);
      setSelectedWallpaperIds([]);
      qc.invalidateQueries({ queryKey: ['wallpapers'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const statusTag = (s: Wallpaper['status']) => {
    const map: Record<string, string> = { pending: 'default', ready: 'success', error: 'error' };
    return <Tag color={map[s]}>{s === 'ready' ? '就绪' : s === 'pending' ? '待下载' : '错误'}</Tag>;
  };

  const isVideo = (w: Wallpaper) => {
    if (!w.local_path) return false;
    return VIDEO_EXT.some((e) => w.local_path!.toLowerCase().endsWith(e));
  };

  return (
    <div>
      <Space className="page-toolbar" wrap>
        <Input.Search
          placeholder="主题关键词"
          allowClear
          onSearch={(v) => { setFilters((f) => ({ ...f, keyword: v })); setPage(1); }}
          style={{ width: 200 }}
        />
        <Select
          placeholder="来源"
          allowClear
          style={{ width: 110 }}
          options={[
            { value: 'pixabay', label: 'Pixabay' },
            { value: 'pexels', label: 'Pexels' },
            { value: 'local', label: '本地' },
          ]}
          onChange={(v) => { setFilters((f) => ({ ...f, source: v })); setPage(1); }}
        />
        <Button type="primary" onClick={() => { setSearchOpen(true); setSearchStep('input'); }}>
          在线搜索素材
        </Button>
        <Button onClick={() => { setImportOpen(true); setImportTab('upload'); }}>导入本地</Button>
        <RefreshButton queryKeys={[['wallpapers']]} />
        <Popconfirm
          title={`确认删除选中的 ${selectedWallpaperIds.length} 个素材？`}
          onConfirm={() => batchDelMut.mutate(selectedWallpaperIds)}
          okText="确认删除"
          cancelText="取消"
          disabled={selectedWallpaperIds.length === 0}
        >
          <Button
            danger
            disabled={selectedWallpaperIds.length === 0}
            loading={batchDelMut.isPending}
          >
            批量删除{selectedWallpaperIds.length > 0 && ` (${selectedWallpaperIds.length})`}
          </Button>
        </Popconfirm>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          支持视频（mp4/mov/...）和图片（jpg/png）。图片会自动转 Ken Burns 动态效果。
        </Typography.Text>
      </Space>

      <Table<Wallpaper>
        rowKey="id"
        loading={isLoading}
        dataSource={data?.items}
        rowSelection={{
          selectedRowKeys: selectedWallpaperIds,
          onChange: (keys) => setSelectedWallpaperIds(keys as string[]),
          // 翻页/筛选后 dataSource 整体替换，保留不在当前结果里的勾选
          preserveSelectedRowKeys: true,
        }}
        pagination={{
          current: page, pageSize: 20, total: data?.total ?? 0,
          onChange: setPage, showTotal: (t) => `共 ${t} 条`,
        }}
        columns={[
          {
            title: '预览', width: 100, render: (_, r) => {
              const thumb = r.cover_url || (isVideo(r) ? null : r.local_path ? mediaUrl(r.local_path) : null);
              if (thumb) {
                return (
                  <img
                    src={thumb} alt=""
                    style={{ width: 80, height: 50, objectFit: 'cover', borderRadius: 4, cursor: 'pointer' }}
                    onClick={() => setPreview(r)}
                  />
                );
              }
              return <span style={{ color: '#ccc' }}>无</span>;
            },
          },
          { title: '来源', dataIndex: 'source', width: 90, render: (s) => <Tag>{s}</Tag> },
          { title: '主题', dataIndex: 'theme', width: 120 },
          {
            title: '类型', width: 80, render: (_, r) =>
              isVideo(r) ? <Tag color="blue">视频</Tag> : <Tag color="cyan">图片</Tag>,
          },
          {
            title: '分辨率', width: 120, render: (_, r) =>
              r.width && r.height ? `${r.width}×${r.height}` : '-',
          },
          {
            title: '时长', width: 90, render: (_, r) =>
              r.duration ? `${r.duration.toFixed(1)}s` : '-',
          },
          {
            title: '标签', dataIndex: 'tags', width: 180, ellipsis: true,
            render: (tags: string[]) =>
              tags && tags.length
                ? tags.slice(0, 3).map((t) => <Tag key={t}>{t}</Tag>)
                : <span style={{ color: '#ccc' }}>-</span>,
          },
          { title: '状态', dataIndex: 'status', width: 90, render: statusTag },
          {
            title: '操作', width: 200, render: (_, r) => (
              <Space size="small">
                <Button
                  type="link" size="small"
                  disabled={r.status !== 'ready' || !r.local_path}
                  onClick={() => setPreview(r)}
                >
                  预览
                </Button>
                <Tooltip title="在资源管理器中打开素材文件">
                  <Button
                    type="link" size="small"
                    icon={<FolderOpenOutlined />}
                    disabled={r.status !== 'ready' || !r.local_path}
                    onClick={() => openPathMut.mutate({ path: r.local_path!, select: true })}
                  />
                </Tooltip>
                <Tooltip title="编辑标签/分辨率">
                  <Button
                    type="link" size="small"
                    icon={<EditOutlined />}
                    onClick={() => openEdit(r)}
                  />
                </Tooltip>
                <Popconfirm title="删除该素材？" onConfirm={() => delMut.mutate(r.id)}>
                  <Button type="link" danger size="small">删除</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />

      {/* 搜索弹窗：两阶段 —— 阶段1输入关键词+类型，阶段2勾选结果 */}
      <Modal
        title={searchStep === 'input' ? '搜索素材' : `搜索结果（共 ${searchResults.length} 个）`}
        open={searchOpen}
        onCancel={closeSearch}
        footer={
          searchStep === 'input'
            ? [
                <Button key="cancel" onClick={closeSearch}>取消</Button>,
                <Button
                  key="search"
                  type="primary"
                  loading={searchPreviewLoading}
                  onClick={handleSearchPreview}
                >
                  搜索
                </Button>,
              ]
            : [
                <Button
                  key="back"
                  onClick={() => {
                    setSearchStep('input');
                    setSearchResults([]);
                    setSelectedMetaKeys([]);
                  }}
                >
                  返回重新搜索
                </Button>,
                <Button key="cancel" onClick={closeSearch}>取消</Button>,
                <Button
                  key="download"
                  type="primary"
                  disabled={selectedMetaKeys.length === 0}
                  loading={downloadBatchMut.isPending}
                  onClick={() => downloadBatchMut.mutate()}
                >
                  下载选中{selectedMetaKeys.length > 0 && ` (${selectedMetaKeys.length})`}
                </Button>,
              ]
        }
        width={searchStep === 'results' ? 760 : 480}
      >
        {searchStep === 'input' ? (
          <Space direction="vertical" style={{ width: '100%' }}>
            <div>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>关键词</Typography.Text>
              <Input
                placeholder="如 nature / city / space"
                value={searchKw}
                onChange={(e) => setSearchKw(e.target.value)}
                onPressEnter={handleSearchPreview}
              />
            </div>
            <div>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>素材源</Typography.Text>
              <Select
                value={searchSource}
                onChange={(v) => setSearchSource(v)}
                style={{ width: '100%' }}
                options={[
                  { value: 'pixabay', label: 'Pixabay（图片+视频）' },
                  { value: 'pexels', label: 'Pexels（图片+视频）' },
                ]}
              />
            </div>
            <Space style={{ width: '100%' }} styles={{ item: { flex: 1 } }}>
              <div style={{ flex: 1 }}>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>素材类型</Typography.Text>
                <Select
                  value={searchMediaType}
                  onChange={(v) => setSearchMediaType(v)}
                  style={{ width: '100%' }}
                  options={[
                    { value: 'image', label: '图片' },
                    { value: 'video', label: '视频' },
                  ]}
                />
              </div>
              <div style={{ flex: 1 }}>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  方向{searchMediaType === 'video' ? '（仅图片有效）' : ''}
                </Typography.Text>
                <Select
                  value={searchOrientation}
                  onChange={(v) => setSearchOrientation(v)}
                  style={{ width: '100%' }}
                  disabled={searchMediaType === 'video'}
                  options={[
                    { value: 'all', label: '全部' },
                    { value: 'horizontal', label: '横屏' },
                    { value: 'vertical', label: '竖屏' },
                  ]}
                />
              </div>
            </Space>
            <Tag color="warning">
              ⚠️ {searchSource === 'pexels' ? 'Pexels' : 'Pixabay'} 素材仅供个人学习与本地使用，
              需在 .env 配置 {searchSource === 'pexels' ? 'PEXELS_API_KEY' : 'PIXABAY_API_KEY'}
            </Tag>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              ℹ️ 搜索后在结果中预览缩略图，勾选需要的素材再下载
            </Typography.Text>
          </Space>
        ) : (
          <div>
            <div style={{ marginBottom: 12, display: 'flex', gap: 8 }}>
              <Button
                size="small"
                onClick={() =>
                  setSelectedMetaKeys(searchResults.map((m) => `${m.source}:${m.source_id}`))
                }
              >
                全选
              </Button>
              <Button size="small" onClick={() => setSelectedMetaKeys([])}>
                取消全选
              </Button>
              <Typography.Text type="secondary" style={{ lineHeight: '24px' }}>
                已选 {selectedMetaKeys.length} / {searchResults.length} 个
              </Typography.Text>
            </div>
            <Table<MaterialMeta>
              rowKey={(r) => `${r.source}:${r.source_id}`}
              dataSource={searchResults}
              size="small"
              scroll={{ y: 420 }}
              pagination={false}
              rowSelection={{
                selectedRowKeys: selectedMetaKeys,
                onChange: (keys) => setSelectedMetaKeys(keys as string[]),
                // 再次搜索后结果集替换，保留之前勾选（可跨搜索累计下载）
                preserveSelectedRowKeys: true,
              }}
              columns={[
                {
                  title: '预览', width: 110, render: (_: any, r: MaterialMeta) => (
                    <img
                      src={r.cover_url}
                      alt=""
                      style={{
                        width: 90, height: 56, objectFit: 'cover', borderRadius: 4,
                        background: '#f0f0f0', display: 'block',
                      }}
                    />
                  ),
                },
                {
                  title: '类型', width: 70, render: (_: any, r: MaterialMeta) =>
                    r.media_type === 'video' ? <Tag color="blue">视频</Tag> : <Tag color="cyan">图片</Tag>,
                },
                {
                  title: '分辨率', width: 110, render: (_: any, r: MaterialMeta) =>
                    r.width && r.height ? `${r.width}×${r.height}` : '-',
                },
                {
                  title: '时长', width: 80, render: (_: any, r: MaterialMeta) =>
                    r.media_type === 'video' && r.duration ? `${r.duration.toFixed(0)}s` : '-',
                },
                {
                  title: '标签', dataIndex: 'tags', ellipsis: true,
                  render: (tags: string[]) => (tags || []).slice(0, 4).join(', '),
                },
              ]}
            />
          </div>
        )}
      </Modal>

      {/* 本地导入：拖拽上传 / 路径导入 两个 Tab */}
      <Modal
        title="导入本地素材"
        open={importOpen}
        onCancel={() => setImportOpen(false)}
        onOk={() => (importTab === 'upload' ? uploadMut.mutate() : importMut.mutate())}
        confirmLoading={uploadMut.isPending || importMut.isPending}
        okText={importTab === 'upload' ? '上传导入' : '导入'}
        okButtonProps={{
          disabled: importTab === 'upload' ? uploadFiles.length === 0 : !importPath.trim(),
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
                    accept=".mp4,.mkv,.mov,.webm,.avi,.m4v,.flv,.jpg,.jpeg,.png,.webp,.bmp"
                  >
                    <p className="ant-upload-drag-icon">
                      <InboxOutlined />
                    </p>
                    <p className="ant-upload-text">点击或拖拽文件到此区域上传</p>
                    <p className="ant-upload-hint">
                      支持多文件批量上传，视频 (mp4/mov/webm…) 与图片 (jpg/png…) 均可
                    </p>
                  </Upload.Dragger>
                  <div>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      主题（可空，应用于本次上传的全部文件）
                    </Typography.Text>
                    <Input
                      placeholder="如 nature / city"
                      value={uploadTheme}
                      onChange={(e) => setUploadTheme(e.target.value)}
                    />
                  </div>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    ℹ️ 文件将保存到 data/wallpapers 并自动探测分辨率/时长。视频直接用作循环背景；
                    图片自动生成 Ken Burns 缓慢缩放效果。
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
                      文件路径 *
                    </Typography.Text>
                    <Input
                      placeholder="完整路径，如 D:/materials/bg.mp4 或 bg.jpg"
                      value={importPath}
                      onChange={(e) => setImportPath(e.target.value)}
                    />
                  </div>
                  <div>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>主题（可空）</Typography.Text>
                    <Input
                      placeholder="如 nature / city"
                      value={importTheme}
                      onChange={(e) => setImportTheme(e.target.value)}
                    />
                  </div>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    ℹ️ 适用于服务端可直接访问的本地文件（会复制到 data/wallpapers）。
                  </Typography.Text>
                </Space>
              ),
            },
          ]}
        />
      </Modal>

      {/* 编辑素材元数据 */}
      <Modal
        title="编辑素材"
        open={editOpen}
        onCancel={() => { setEditOpen(false); setEditingId(null); }}
        onOk={() => editForm.submit()}
        confirmLoading={editMut.isPending}
        okText="保存"
        destroyOnClose
        width={520}
      >
        <Form form={editForm} layout="vertical" onFinish={(v) => editMut.mutate(v)}>
          <Form.Item name="theme" label="主题">
            <Input placeholder="如 nature / city" />
          </Form.Item>
          <Form.Item
            name="tags"
            label="标签"
            tooltip="用于搜索与合成时筛选匹配。回车或逗号添加。"
          >
            <Select
              mode="tags"
              placeholder="输入标签后回车"
              tokenSeparators={[',']}
              style={{ width: '100%' }}
            />
          </Form.Item>
          <Space style={{ width: '100%' }} styles={{ item: { flex: 1 } }}>
            <Form.Item name="width" label="宽 (px)" style={{ flex: 1 }}>
              <InputNumber min={1} max={16384} style={{ width: '100%' }} placeholder="如 1920" />
            </Form.Item>
            <Form.Item name="height" label="高 (px)" style={{ flex: 1 }}>
              <InputNumber min={1} max={16384} style={{ width: '100%' }} placeholder="如 1080" />
            </Form.Item>
            <Form.Item name="duration" label="时长 (秒)" style={{ flex: 1 }}>
              <InputNumber min={0} step={0.1} style={{ width: '100%' }} placeholder="如 12.5" />
            </Form.Item>
          </Space>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            ℹ️ 分辨率/时长可手动修正（探测失败或想覆盖时）。留空则不修改原值。
          </Typography.Text>
        </Form>
      </Modal>

      {/* 预览抽屉 */}
      <Drawer
        title="素材预览"
        open={!!preview}
        onClose={() => setPreview(null)}
        width={720}
        extra={
          preview?.local_path ? (
            <Tooltip title="在资源管理器中选中文件">
              <Button
                icon={<FolderOpenOutlined />}
                onClick={() => openPathMut.mutate({ path: preview.local_path!, select: true })}
                loading={openPathMut.isPending}
              >
                打开文件夹
              </Button>
            </Tooltip>
          ) : undefined
        }
      >
        {preview?.local_path && isVideo(preview) && (
          <video
            src={mediaUrl(preview.local_path) ?? ''}
            controls autoPlay loop
            style={{ width: '100%', borderRadius: 8, background: '#000' }}
          />
        )}
        {preview?.local_path && !isVideo(preview) && (
          <img
            src={mediaUrl(preview.local_path) ?? ''}
            alt=""
            style={{ width: '100%', borderRadius: 8 }}
          />
        )}
        {preview && (
          <div style={{ marginTop: 16 }}>
            <Typography.Paragraph>
              <strong>{preview.theme ?? '未分类'}</strong> · {preview.source}
            </Typography.Paragraph>
            {preview.width && preview.height && (
              <Typography.Text type="secondary">
                {preview.width}×{preview.height}
                {preview.duration ? ` · ${preview.duration.toFixed(1)}s` : ''}
              </Typography.Text>
            )}
          </div>
        )}
      </Drawer>
    </div>
  );
}
