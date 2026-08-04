import { useState } from 'react';
import {
  Button,
  Drawer,
  Input,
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
import { wallpapersApi } from '@/api/wallpapers';
import type { Wallpaper } from '@/types';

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

  const [searchOpen, setSearchOpen] = useState(false);
  const [searchKw, setSearchKw] = useState('');
  const [searchSrc, setSearchSrc] = useState('pexels');

  const [importOpen, setImportOpen] = useState(false);
  const [importPath, setImportPath] = useState('');
  const [importTheme, setImportTheme] = useState('');

  const [preview, setPreview] = useState<Wallpaper | null>(null);

  const [selectedWallpaperIds, setSelectedWallpaperIds] = useState<string[]>([]);

  const { data, isLoading } = useQuery({
    queryKey: ['wallpapers', filters, page],
    queryFn: () => wallpapersApi.list({ ...filters, page, page_size: 20 }),
  });

  const searchMut = useMutation({
    mutationFn: () => wallpapersApi.search(searchKw, searchSrc),
    onSuccess: (res) => {
      message.success(`已提交壁纸爬取任务: ${res.job_id.slice(0, 8)}…`);
      setSearchOpen(false);
      setSearchKw('');
    },
    onError: (e: Error) => message.error(e.message),
  });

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

  const delMut = useMutation({
    mutationFn: (id: string) => wallpapersApi.remove(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['wallpapers'] }),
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
            { value: 'pexels', label: 'Pexels' },
            { value: 'pixabay', label: 'Pixabay' },
            { value: 'local', label: '本地' },
          ]}
          onChange={(v) => { setFilters((f) => ({ ...f, source: v })); setPage(1); }}
        />
        <Button
          type="primary"
          onClick={() => { setSearchOpen(false); setImportOpen(true); }}
        >
          导入本地
        </Button>
        <Button onClick={() => setSearchOpen(true)}>在线爬取</Button>
        <Popconfirm
          title={`确认删除选中的 ${selectedWallpaperIds.length} 张壁纸？`}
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
          { title: '状态', dataIndex: 'status', width: 90, render: statusTag },
          {
            title: '操作', width: 120, render: (_, r) => (
              <Space size="small">
                <Button
                  type="link" size="small"
                  disabled={r.status !== 'ready' || !r.local_path}
                  onClick={() => setPreview(r)}
                >
                  预览
                </Button>
                <Popconfirm title="删除该壁纸？" onConfirm={() => delMut.mutate(r.id)}>
                  <Button type="link" danger size="small">删除</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />

      {/* 在线爬取 */}
      <Modal
        title="搜索并下载壁纸"
        open={searchOpen}
        onCancel={() => setSearchOpen(false)}
        onOk={() => searchMut.mutate()}
        confirmLoading={searchMut.isPending}
        okText="提交任务"
      >
        <Space direction="vertical" style={{ width: '100%' }}>
          <Input
            placeholder="主题关键词，如 nature / city / space"
            value={searchKw}
            onChange={(e) => setSearchKw(e.target.value)}
          />
          <Select
            value={searchSrc}
            onChange={setSearchSrc}
            style={{ width: '100%' }}
            options={[
              { value: 'pexels', label: 'Pexels（需 API Key）' },
              { value: 'pixabay', label: 'Pixabay（需 API Key）' },
            ]}
          />
          <Tag color="warning">阶段 1：需配置 API Key，未配置时此功能不可用</Tag>
        </Space>
      </Modal>

      {/* 本地导入 */}
      <Modal
        title="导入本地壁纸"
        open={importOpen}
        onCancel={() => setImportOpen(false)}
        onOk={() => importMut.mutate()}
        confirmLoading={importMut.isPending}
        okText="导入"
        width={520}
      >
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <div>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>文件路径 *</Typography.Text>
            <Input
              placeholder="完整路径，如 D:/wallpapers/bg.mp4 或 bg.jpg"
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
            ℹ️ 视频(mp4/mov/webm) 直接用作循环背景；图片(jpg/png) 自动生成 Ken Burns 缓慢缩放效果。
          </Typography.Text>
        </Space>
      </Modal>

      {/* 预览抽屉 */}
      <Drawer
        title="壁纸预览"
        open={!!preview}
        onClose={() => setPreview(null)}
        width={720}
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
