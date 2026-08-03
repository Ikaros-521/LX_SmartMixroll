import { useState } from 'react';
import {
  Button,
  Form,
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
import { clipsApi } from '@/api/clips';
import { useJobsStore } from '@/stores/jobsStore';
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

  // 批量合成弹窗
  const [batchOpen, setBatchOpen] = useState(false);
  const [batchForm] = Form.useForm();
  const [selectedSongIds, setSelectedSongIds] = useState<string[]>([]);

  const { data, isLoading } = useQuery({
    queryKey: ['songs', filters, page],
    queryFn: () => songsApi.list({ ...filters, page, page_size: 20 }),
    // 有爬取/合成任务运行时定期刷新（让搜索下载的歌自动出现在列表）
    refetchInterval: () => {
      const jobs = useJobsStore.getState().jobs;
      const hasActive = Object.values(jobs).some(
        (j) => (j.type === 'crawl_song' || j.type === 'render_clip')
          && (j.status === 'running' || j.status === 'pending')
      );
      return hasActive ? 3000 : false;
    },
  });

  const searchMut = useMutation({
    mutationFn: () => songsApi.search(searchKw, searchSrc),
    onSuccess: (res) => {
      message.success(`已提交爬取任务: ${res.job_id.slice(0, 8)}…，下载完成后自动显示`);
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

  const batchRenderMut = useMutation({
    mutationFn: (v: { ratio: '16:9' | '9:16'; mode: 'full' | 'high_chorus' }) =>
      clipsApi.renderBatch({
        song_ids: selectedSongIds,
        ratio: v.ratio,
        mode: v.mode,
        skip_existing: true,
      }),
    onSuccess: (res) => {
      message.success(
        `已提交 ${res.total} 个合成任务` +
          (res.skipped.length ? `，跳过 ${res.skipped.length} 个（已存在或未就绪）` : '')
      );
      setBatchOpen(false);
      setSelectedSongIds([]);
      batchForm.resetFields();
      qc.invalidateQueries({ queryKey: ['clips'] });
    },
    onError: (e: Error) => message.error(e.message),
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
        <Button
          disabled={selectedSongIds.length === 0}
          onClick={() => setBatchOpen(true)}
        >
          批量合成{selectedSongIds.length > 0 && ` (${selectedSongIds.length})`}
        </Button>
      </Space>

      <Table<Song>
        rowKey="id"
        loading={isLoading}
        dataSource={data?.items}
        rowSelection={{
          selectedRowKeys: selectedSongIds,
          onChange: (keys) => setSelectedSongIds(keys as string[]),
        }}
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
              { value: 'netease', label: '网易云（在线搜索+下载，含歌词）' },
            ]}
          />
          <Tag color="warning">⚠️ 仅限个人使用，公开分发需版权授权</Tag>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            ℹ️ 搜索后自动下载音频+歌词。部分歌曲可能因版权限制无法下载。
          </Typography.Text>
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

      {/* 批量合成弹窗 */}
      <Modal
        title={`批量合成 ${selectedSongIds.length} 首`}
        open={batchOpen}
        onCancel={() => setBatchOpen(false)}
        onOk={() => batchForm.submit()}
        confirmLoading={batchRenderMut.isPending}
        okText="提交批量合成"
        destroyOnClose
        width={480}
      >
        <Form
          form={batchForm}
          layout="vertical"
          onFinish={(v) => batchRenderMut.mutate(v)}
          initialValues={{ ratio: '16:9', mode: 'full' }}
        >
          <Typography.Paragraph>
            将为选中的 <strong>{selectedSongIds.length}</strong> 首歌曲各生成一个视频片段，
            后台按并发上限排队执行（可在「任务」页查看进度）。
          </Typography.Paragraph>
          <Space style={{ width: '100%' }} styles={{ item: { flex: 1 } }}>
            <Form.Item name="ratio" label="宽高比" style={{ flex: 1 }}>
              <Select options={[
                { value: '16:9', label: '16:9 横屏 (1920×1080)' },
                { value: '9:16', label: '9:16 竖屏 (1080×1920)' },
              ]} />
            </Form.Item>
            <Form.Item name="mode" label="播放模式" style={{ flex: 1 }}>
              <Select options={[
                { value: 'full', label: '完整播放' },
                { value: 'high_chorus', label: '截取高潮（自动检测）' },
              ]} />
            </Form.Item>
          </Space>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            ℹ️ 已有同规格（宽高比+模式）就绪片段的歌曲会自动跳过。
          </Typography.Text>
          <br />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            🎵 「截取高潮」检测模式由后端 .env 的 CHORUS_DETECT_MODE 决定
            （energy=能量法 / llm=LLM 语义判断，需配 LLM_API_KEY）。
          </Typography.Text>
        </Form>
      </Modal>
    </div>
  );
}
