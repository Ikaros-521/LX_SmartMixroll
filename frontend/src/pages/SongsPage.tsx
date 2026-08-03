import { useState } from 'react';
import {
  Button,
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
import { songsApi } from '@/api/songs';
import type { Song } from '@/types';

export default function SongsPage() {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [filters, setFilters] = useState<{ keyword?: string; source?: string; status?: string }>({});
  const [page, setPage] = useState(1);

  // 搜索弹窗
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchKw, setSearchKw] = useState('');
  const [searchSrc, setSearchSrc] = useState('netease');

  // 本地导入弹窗
  const [importOpen, setImportOpen] = useState(false);
  const [importPath, setImportPath] = useState('');
  const [importTitle, setImportTitle] = useState('');
  const [importArtist, setImportArtist] = useState('');
  const [importLrc, setImportLrc] = useState('');

  const { data, isLoading } = useQuery({
    queryKey: ['songs', filters, page],
    queryFn: () => songsApi.list({ ...filters, page, page_size: 20 }),
  });

  const searchMut = useMutation({
    mutationFn: () => songsApi.search(searchKw, searchSrc),
    onSuccess: (res) => {
      message.success(`已提交爬取任务: ${res.job_id.slice(0, 8)}…`);
      setSearchOpen(false);
      setSearchKw('');
    },
    onError: (e: Error) => message.error(e.message),
  });

  const importMut = useMutation({
    mutationFn: () => songsApi.importLocal({
      file_path: importPath,
      title: importTitle || undefined,
      artist: importArtist || undefined,
      lrc_path: importLrc || undefined,
      copy: true,
    }),
    onSuccess: () => {
      message.success('导入成功');
      setImportOpen(false);
      setImportPath('');
      setImportTitle('');
      setImportArtist('');
      setImportLrc('');
      qc.invalidateQueries({ queryKey: ['songs'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const delMut = useMutation({
    mutationFn: (id: string) => songsApi.remove(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['songs'] }),
  });

  const statusTag = (s: Song['status']) => {
    const map: Record<string, string> = { pending: 'default', ready: 'success', error: 'error' };
    return <Tag color={map[s]}>{s === 'ready' ? '就绪' : s === 'pending' ? '待下载' : '错误'}</Tag>;
  };

  return (
    <div>
      <Space className="page-toolbar" wrap>
        <Input.Search
          placeholder="标题/歌手关键词"
          allowClear
          onSearch={(v) => { setFilters((f) => ({ ...f, keyword: v })); setPage(1); }}
          style={{ width: 220 }}
        />
        <Select
          placeholder="来源"
          allowClear
          style={{ width: 120 }}
          options={[
            { value: 'netease', label: '网易云' },
            { value: 'local', label: '本地' },
            { value: 'ytdlp', label: 'yt-dlp' },
          ]}
          onChange={(v) => { setFilters((f) => ({ ...f, source: v })); setPage(1); }}
        />
        <Button type="primary" onClick={() => setSearchOpen(true)}>
          搜索/爬取
        </Button>
        <Button onClick={() => setImportOpen(true)}>导入本地</Button>
      </Space>

      <Table<Song>
        rowKey="id"
        loading={isLoading}
        dataSource={data?.items}
        pagination={{
          current: page,
          pageSize: 20,
          total: data?.total ?? 0,
          onChange: setPage,
          showTotal: (t) => `共 ${t} 条`,
        }}
        columns={[
          {
            title: '标题', dataIndex: 'title', ellipsis: true,
            render: (v, r) => (
              <span>
                {v}
                {r.lrc_path && <span title="已关联歌词" style={{ marginLeft: 4 }}>🎵</span>}
              </span>
            ),
          },
          { title: '歌手', dataIndex: 'artist', width: 140 },
          { title: '来源', dataIndex: 'source', width: 90, render: (s) => <Tag>{s}</Tag> },
          { title: '风格', dataIndex: 'style', width: 100 },
          { title: '主题', dataIndex: 'theme', width: 100 },
          {
            title: '时长', width: 80, render: (_, r) =>
              r.duration ? `${Math.floor(r.duration / 60)}:${String(Math.round(r.duration % 60)).padStart(2, '0')}` : '-',
          },
          {
            title: '热度', dataIndex: 'heat', width: 80, sorter: (a, b) => a.heat - b.heat,
          },
          { title: '状态', dataIndex: 'status', width: 90, render: statusTag },
          {
            title: '操作', width: 100, render: (_, r) => (
              <Popconfirm
                title="删除该歌曲？"
                onConfirm={() => delMut.mutate(r.id)}
              >
                <Button type="link" danger size="small">删除</Button>
              </Popconfirm>
            ),
          },
        ]}
      />

      <Modal
        title="搜索并爬取音乐"
        open={searchOpen}
        onCancel={() => setSearchOpen(false)}
        onOk={() => searchMut.mutate()}
        confirmLoading={searchMut.isPending}
        okText="提交任务"
      >
        <Space direction="vertical" style={{ width: '100%' }}>
          <Input
            placeholder="搜索关键词（歌名/歌手）"
            value={searchKw}
            onChange={(e) => setSearchKw(e.target.value)}
          />
          <Select
            value={searchSrc}
            onChange={setSearchSrc}
            style={{ width: '100%' }}
            options={[
              { value: 'netease', label: '网易云（推荐，含歌词）' },
              { value: 'ytdlp', label: 'yt-dlp（兜底）' },
            ]}
          />
          <Tag color="warning">⚠️ 仅限个人使用，公开分发需版权授权</Tag>
        </Space>
      </Modal>

      <Modal
        title="导入本地音频"
        open={importOpen}
        onCancel={() => setImportOpen(false)}
        onOk={() => importMut.mutate()}
        confirmLoading={importMut.isPending}
        okText="导入"
        width={520}
      >
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <div>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>音频文件路径 *</Typography.Text>
            <Input
              placeholder="完整路径，如 D:/music/song.mp3"
              value={importPath}
              onChange={(e) => setImportPath(e.target.value)}
            />
          </div>
          <Space style={{ width: '100%' }} styles={{ item: { flex: 1 } }}>
            <div style={{ flex: 1 }}>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>标题（可空）</Typography.Text>
              <Input
                placeholder="默认用文件名"
                value={importTitle}
                onChange={(e) => setImportTitle(e.target.value)}
              />
            </div>
            <div style={{ flex: 1 }}>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>歌手（可空）</Typography.Text>
              <Input
                value={importArtist}
                onChange={(e) => setImportArtist(e.target.value)}
              />
            </div>
          </Space>
          <div>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              歌词文件路径（可空，不填会自动探测同名 .lrc）
            </Typography.Text>
            <Input
              placeholder="如 D:/music/song.lrc"
              value={importLrc}
              onChange={(e) => setImportLrc(e.target.value)}
            />
          </div>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            ℹ️ 文件会被复制到 data/audio 统一管理。支持的格式：mp3/wav/flac/m4a/aac 等。
          </Typography.Text>
        </Space>
      </Modal>
    </div>
  );
}
