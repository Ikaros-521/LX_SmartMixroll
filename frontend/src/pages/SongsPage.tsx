import { useEffect, useRef, useState } from 'react';
import dayjs from 'dayjs';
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
  Tooltip,
  Typography,
  App,
  Slider,
} from 'antd';
import {
  PlayCircleOutlined,
  PauseCircleOutlined,
  SoundOutlined,
  FolderOpenOutlined,
} from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { songsApi } from '@/api/songs';
import { clipsApi } from '@/api/clips';
import { templatesApi } from '@/api/templates';
import { systemApi } from '@/api/system';
import { useJobsStore } from '@/stores/jobsStore';
import { RefreshButton } from '@/components/RefreshButton';
import type { Song, SongMeta } from '@/types';

// 音乐源中文名映射（来源 Tag / 筛选展示复用）
const SOURCE_LABELS: Record<string, string> = {
  netease: '网易云',
  kuwo: '酷我',
  local: '本地',
  ytdlp: 'yt-dlp',
};

export default function SongsPage() {
  const qc = useQueryClient();
  const { message, notification, modal } = App.useApp();
  const [filters, setFilters] = useState<{ keyword?: string; source?: string; status?: string }>({});
  const [page, setPage] = useState(1);

  // 搜索弹窗（两阶段：输入关键词 → 勾选结果 → 下载）
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchStep, setSearchStep] = useState<'input' | 'results'>('input');
  const [searchKw, setSearchKw] = useState('');
  const [searchSrc, setSearchSrc] = useState('netease');
  const [searchResults, setSearchResults] = useState<SongMeta[]>([]);
  const [selectedMetaKeys, setSelectedMetaKeys] = useState<string[]>([]);
  const [searchPreviewLoading, setSearchPreviewLoading] = useState(false);

  // 网易云登录
  const [neteaseLoggedIn, setNeteaseLoggedIn] = useState(false);
  const [neteaseNickname, setNeteaseNickname] = useState('');
  const [loginMode, setLoginMode] = useState<'phone' | 'cookie'>('phone');
  const [loginPhone, setLoginPhone] = useState('');
  const [loginPassword, setLoginPassword] = useState('');
  const [loginCookie, setLoginCookie] = useState('');
  const [loginLoading, setLoginLoading] = useState(false);

  // 搜索结果的试听播放
  const previewAudioRef = useRef<HTMLAudioElement | null>(null);
  const [previewPlayingKey, setPreviewPlayingKey] = useState<string | null>(null);
  const [previewLoadingKey, setPreviewLoadingKey] = useState<string | null>(null);

  // 打开搜索弹窗时查询登录状态
  const handleOpenSearch = () => {
    setSearchOpen(true);
    setSearchStep('input');
    songsApi.neteaseStatus().then((res) => {
      setNeteaseLoggedIn(res.logged_in);
      setNeteaseNickname(res.info?.nickname || '');
    }).catch(() => {});
  };

  const handleLogin = async () => {
    setLoginLoading(true);
    try {
      const res = await songsApi.neteaseLogin({
        phone: loginMode === 'phone' ? loginPhone : undefined,
        password: loginMode === 'phone' ? loginPassword : undefined,
        cookie: loginMode === 'cookie' ? loginCookie : undefined,
      });
      if (res.ok) {
        setNeteaseLoggedIn(true);
        setNeteaseNickname(res.nickname || '');
        setLoginPhone('');
        setLoginPassword('');
        setLoginCookie('');
        message.success(`登录成功: ${res.nickname}`);
      } else {
        message.error(res.error || '登录失败');
      }
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setLoginLoading(false);
    }
  };

  const handleLogout = async () => {
    try {
      await songsApi.neteaseLogout();
      setNeteaseLoggedIn(false);
      setNeteaseNickname('');
      message.success('已登出');
    } catch (e: any) {
      message.error(e.message);
    }
  };

  // 搜索结果中的试听播放（已入库的直接播本地文件，其余走在线试听）
  const handlePreviewPlay = async (meta: SongMeta) => {
    const key = `${meta.source}:${meta.source_id}`;
    const audio = previewAudioRef.current;
    if (!audio) return;

    // 点击同一首：切换 播放/暂停
    if (previewPlayingKey === key) {
      if (audio.paused) {
        audio.play().catch(() => {});
      } else {
        audio.pause();
      }
      return;
    }

    // 切换歌曲：先停止当前
    audio.pause();
    setPreviewPlayingKey(null);
    setPreviewLoadingKey(key);

    try {
      const lm = meta.local_match;
      if (lm?.has_audio) {
        audio.src = songsApi.audioUrl(lm.id);
      } else {
        const res = await songsApi.previewUrl(meta.source, meta.source_id);
        audio.src = res.url;
      }
      audio.play().catch(() => message.error('试听播放失败'));
      setPreviewPlayingKey(key);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setPreviewLoadingKey(null);
    }
  };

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

  // 批量合成弹窗打开时才加载模板列表
  const templatesList = useQuery({
    queryKey: ['templates'],
    queryFn: templatesApi.list,
    enabled: batchOpen,
  });

  // 播放器状态
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [playingId, setPlayingId] = useState<string | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [volume, setVolume] = useState(0.8);
  const [playingSong, setPlayingSong] = useState<Song | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ['songs', filters, page],
    queryFn: () => songsApi.list({ ...filters, page, page_size: 20 }),
    // 有爬取/合成任务运行时定期刷新（让搜索下载的歌自动出现在列表）
    refetchInterval: () => {
      const jobs = useJobsStore.getState().jobs;
      const hasActive = Object.values(jobs).some(
        (j) => (j.type === 'crawl_song' || j.type === 'download_songs' || j.type === 'render_clip')
          && (j.status === 'running' || j.status === 'pending')
      );
      return hasActive ? 3000 : false;
    },
  });

  // 阶段1：搜索预览
  const handleSearchPreview = async () => {
    if (!searchKw.trim()) {
      message.warning('请输入搜索关键词');
      return;
    }
    setSearchPreviewLoading(true);
    try {
      const res = await songsApi.searchPreview(searchKw, searchSrc);
      if (res.songs.length === 0) {
        message.info('未搜索到结果，请尝试其他关键词');
        return;
      }
      setSearchResults(res.songs);
      setSelectedMetaKeys([]);
      setSearchStep('results');
      message.success(`搜索到 ${res.total} 首，请勾选要下载的歌曲`);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setSearchPreviewLoading(false);
    }
  };

  // 换源重搜：失败歌曲一键切到另一个源（网易云↔酷我）搜索同歌名歌曲
  const handleResearchOtherSource = (song: Song) => {
    setSearchKw(`${song.title}${song.artist ? ` ${song.artist}` : ''}`.trim());
    setSearchSrc(song.source === 'netease' ? 'kuwo' : 'netease');
    setSearchOpen(true);
    setSearchStep('input');
    setSearchResults([]);
    setSelectedMetaKeys([]);
  };

  // 追踪当前下载任务，完成后弹通知（感知跳过/失败，不必切到任务页看日志）
  const [downloadJobId, setDownloadJobId] = useState<string | null>(null);
  const trackedJob = useJobsStore((s) => (downloadJobId ? s.jobs[downloadJobId] : undefined));

  useEffect(() => {
    if (!trackedJob) return;
    if (!['success', 'failed', 'interrupted', 'canceled'].includes(trackedJob.status)) return;
    if (trackedJob.status === 'success') {
      const r = (trackedJob.result ?? {}) as Record<string, number>;
      const downloaded = r.downloaded ?? 0;
      const skipped = r.skipped ?? 0;
      const failed = r.failed ?? 0;
      const hasIssue = failed > 0;
      notification[hasIssue ? 'warning' : 'success']({
        message: `下载完成：✓${downloaded} 成功 · ${skipped} 跳过 · ${failed} 失败`,
        description: hasIssue
          ? '失败项可悬停曲库中的「错误」标签查看原因，或点该行「换源重搜」用另一源重新下载'
          : undefined,
        duration: hasIssue ? 0 : 4.5,
      });
    } else {
      notification.error({
        message: '下载任务未成功',
        description: trackedJob.message || undefined,
      });
    }
    setDownloadJobId(null);
  }, [trackedJob, notification]);

  // 阶段2：下载选中（含已入库的先二次确认，避免重复下载）
  const downloadBatchMut = useMutation({
    mutationFn: () => {
      const selected = searchResults.filter((m) =>
        selectedMetaKeys.includes(`${m.source}:${m.source_id}`)
      );
      return songsApi.downloadBatch(selected);
    },
    onSuccess: (res) => {
      message.success(`已提交下载任务: ${res.job_id.slice(0, 8)}…`);
      setDownloadJobId(res.job_id);
      setSearchOpen(false);
      setSearchKw('');
      setSearchResults([]);
      setSelectedMetaKeys([]);
      setSearchStep('input');
    },
    onError: (e: Error) => message.error(e.message),
  });

  const handleDownloadClick = () => {
    const dupCount = searchResults.filter(
      (m) => selectedMetaKeys.includes(`${m.source}:${m.source_id}`) && m.local_match?.has_audio
    ).length;
    if (dupCount > 0) {
      modal.confirm({
        title: `选中的 ${dupCount} 首歌曲已在曲库中`,
        content: '这些歌可直接在结果中试听本地音频，无需重复下载。确定仍要下载吗？',
        okText: '仍要下载',
        cancelText: '返回检查',
        onOk: () => downloadBatchMut.mutate(),
      });
      return;
    }
    downloadBatchMut.mutate();
  };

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

  const openPathMut = useMutation({
    mutationFn: ({ path, select }: { path: string; select?: boolean }) =>
      systemApi.openPath({ path, select_in_folder: select }),
    onError: (e: Error) => message.error(e.message),
  });

  const batchDelMut = useMutation({
    mutationFn: (ids: string[]) => songsApi.removeBatch(ids),
    onSuccess: (res) => {
      message.success(res.message);
      setSelectedSongIds([]);
      qc.invalidateQueries({ queryKey: ['songs'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const batchRenderMut = useMutation({
    mutationFn: (v: {
      ratio: '16:9' | '9:16';
      mode: 'full' | 'high_chorus';
      template_id?: string;
    }) =>
      clipsApi.renderBatch({
        song_ids: selectedSongIds,
        ratio: v.ratio,
        mode: v.mode,
        skip_existing: true,
        template_id: v.template_id,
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

  const statusTag = (s: Song['status'], song?: Song) => {
    const map: Record<string, string> = {
      pending: 'default', ready: 'success', error: 'error', imported: 'cyan',
    };
    const labelMap: Record<string, string> = {
      ready: '就绪', pending: '待下载', error: '错误', imported: '导入',
    };
    const label = labelMap[s] ?? s;
    if (s === 'error' && song?.error) {
      return (
        <Tooltip title={song.error} placement="topLeft">
          <Tag color={map[s]}>{label}</Tag>
        </Tooltip>
      );
    }
    return <Tag color={map[s]}>{label}</Tag>;
  };

  const fmtTime = (sec: number) => {
    if (!isFinite(sec) || sec < 0) return '0:00';
    const m = Math.floor(sec / 60);
    const s = Math.round(sec % 60);
    return `${m}:${String(s).padStart(2, '0')}`;
  };

  const handlePlay = (song: Song) => {
    if (!song.audio_path || song.status !== 'ready') {
      message.warning('该歌曲暂无可试听的音频');
      return;
    }
    const audio = audioRef.current!;
    const url = songsApi.audioUrl(song.id);
    if (playingId === song.id) {
      if (isPlaying) {
        audio.pause();
      } else {
        audio.play().catch(() => message.error('播放失败'));
      }
      return;
    }
    audio.src = url;
    audio.volume = volume;
    setPlayingId(song.id);
    setPlayingSong(song);
    setCurrentTime(0);
    setDuration(song.duration || 0);
    audio.play().catch(() => message.error('播放失败'));
  };

  const togglePlayPause = () => {
    const audio = audioRef.current;
    if (!audio || !playingId) return;
    if (isPlaying) audio.pause();
    else audio.play().catch(() => message.error('播放失败'));
  };

  const onSeek = (val: number) => {
    const audio = audioRef.current;
    if (!audio) return;
    audio.currentTime = val;
    setCurrentTime(val);
  };

  const onVolumeChange = (val: number) => {
    setVolume(val);
    if (audioRef.current) audioRef.current.volume = val;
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
            { value: 'kuwo', label: '酷我' },
            { value: 'local', label: '本地' },
            { value: 'ytdlp', label: 'yt-dlp' },
          ]}
          onChange={(v) => { setFilters((f) => ({ ...f, source: v })); setPage(1); }}
        />
        <Button type="primary" onClick={handleOpenSearch}>
          搜索/爬取
        </Button>
        <RefreshButton queryKeys={[['songs']]} />
        <Button onClick={() => setImportOpen(true)}>导入本地</Button>
        <Button
          disabled={selectedSongIds.length === 0}
          onClick={() => setBatchOpen(true)}
        >
          批量合成{selectedSongIds.length > 0 && ` (${selectedSongIds.length})`}
        </Button>
        <Popconfirm
          title={`确认删除选中的 ${selectedSongIds.length} 首歌曲？`}
          onConfirm={() => batchDelMut.mutate(selectedSongIds)}
          okText="确认删除"
          cancelText="取消"
          disabled={selectedSongIds.length === 0}
        >
          <Button
            danger
            disabled={selectedSongIds.length === 0}
            loading={batchDelMut.isPending}
          >
            批量删除{selectedSongIds.length > 0 && ` (${selectedSongIds.length})`}
          </Button>
        </Popconfirm>
      </Space>

      <Table<Song>
        rowKey="id"
        loading={isLoading}
        dataSource={data?.items}
        // 其余列均为固定宽度；空间不足时标题列（唯一弹性列）会被挤成 0，
        // 设最小总宽让窄窗口出现横向滚动而不是丢失歌名
        scroll={{ x: 1330 }}
        rowSelection={{
          selectedRowKeys: selectedSongIds,
          onChange: (keys) => setSelectedSongIds(keys as string[]),
          // 搜索/翻页后 dataSource 整体替换，保留不在当前结果里的勾选
          preserveSelectedRowKeys: true,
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
            title: '试听',
            width: 60,
            align: 'center',
            render: (_, r) => {
              const disabled = r.status !== 'ready' || !r.audio_path;
              const active = playingId === r.id;
              return (
                <Button
                  type="text"
                  size="small"
                  disabled={disabled}
                  icon={active && isPlaying ? <PauseCircleOutlined /> : <PlayCircleOutlined />}
                  style={{ color: active ? '#1677ff' : undefined, fontSize: 20 }}
                  onClick={() => handlePlay(r)}
                  title={disabled ? '未就绪，无法试听' : active && isPlaying ? '暂停' : '试听'}
                />
              );
            },
          },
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
          { title: '来源', dataIndex: 'source', width: 90, render: (s) => <Tag>{SOURCE_LABELS[s] || s}</Tag> },
          { title: '风格', dataIndex: 'style', width: 100 },
          { title: '主题', dataIndex: 'theme', width: 100 },
          {
            title: '时长', width: 80, render: (_, r) =>
              r.duration ? `${Math.floor(r.duration / 60)}:${String(Math.round(r.duration % 60)).padStart(2, '0')}` : '-',
          },
          {
            title: '热度', dataIndex: 'heat', width: 80, sorter: (a, b) => a.heat - b.heat,
          },
          { title: '状态', dataIndex: 'status', width: 90, render: (_, r) => statusTag(r.status, r) },
          {
            title: '创建时间', dataIndex: 'created_at', width: 150, render: (v) =>
              v ? dayjs(v).format('MM-DD HH:mm:ss') : '-',
          },
          {
            title: '操作', width: 210, render: (_, r) => (
              <Space size="small">
                {r.status === 'error' && r.source !== 'local' && (
                  <Tooltip title={`用${r.source === 'netease' ? '酷我' : '网易云'}源重新搜索这首歌`}>
                    <Button
                      type="link" size="small"
                      onClick={() => handleResearchOtherSource(r)}
                    >
                      换源重搜
                    </Button>
                  </Tooltip>
                )}
                <Tooltip title="在资源管理器中打开音频文件">
                  <Button
                    type="link" size="small"
                    icon={<FolderOpenOutlined />}
                    disabled={r.status !== 'ready' || !r.audio_path}
                    onClick={() => openPathMut.mutate({ path: r.audio_path!, select: true })}
                  />
                </Tooltip>
                <Popconfirm
                  title="删除该歌曲？"
                  onConfirm={() => delMut.mutate(r.id)}
                >
                  <Button type="link" danger size="small">删除</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />

      {/* 搜索弹窗：两阶段 —— 阶段1输入关键词，阶段2勾选结果 */}
      <Modal
        title={searchStep === 'input' ? '搜索音乐' : `搜索结果（共 ${searchResults.length} 首）`}
        open={searchOpen}
        onCancel={() => {
          setSearchOpen(false);
          setSearchStep('input');
          setSearchResults([]);
          setSelectedMetaKeys([]);
          previewAudioRef.current?.pause();
          setPreviewPlayingKey(null);
        }}
        footer={
          searchStep === 'input'
            ? [
                <Button key="cancel" onClick={() => setSearchOpen(false)}>
                  取消
                </Button>,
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
                    previewAudioRef.current?.pause();
                    setPreviewPlayingKey(null);
                  }}
                >
                  返回重新搜索
                </Button>,
                <Button key="cancel" onClick={() => {
                  setSearchOpen(false);
                  setSearchStep('input');
                  setSearchResults([]);
                  setSelectedMetaKeys([]);
                  previewAudioRef.current?.pause();
                  setPreviewPlayingKey(null);
                }}>
                  取消
                </Button>,
                <Button
                  key="download"
                  type="primary"
                  disabled={selectedMetaKeys.length === 0}
                  loading={downloadBatchMut.isPending}
                  onClick={handleDownloadClick}
                >
                  下载选中{selectedMetaKeys.length > 0 && ` (${selectedMetaKeys.length})`}
                </Button>,
              ]
        }
        width={searchStep === 'results' ? 760 : 480}
      >
        {searchStep === 'input' ? (
          <Space direction="vertical" style={{ width: '100%' }}>
            <Input
              placeholder="搜索关键词（歌名/歌手）"
              value={searchKw}
              onChange={(e) => setSearchKw(e.target.value)}
              onPressEnter={handleSearchPreview}
            />
            <Select
              value={searchSrc}
              onChange={setSearchSrc}
              style={{ width: '100%' }}
              options={[
                { value: 'netease', label: '网易云（在线搜索）' },
                { value: 'kuwo', label: '酷我音乐（在线搜索）' },
              ]}
            />
            <Tag color="warning">⚠️ 仅限个人使用，公开分发需版权授权</Tag>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              ℹ️ 搜索结果会标注可下载性（可下载 / 需VIP / 仅试听 / 无版权），不可下载的将无法勾选
            </Typography.Text>

            {/* 网易云登录（仅 netease 源；酷我免登录） */}
            {searchSrc === 'netease' && (
            <div
              style={{
                borderTop: '1px solid #f0f0f0',
                paddingTop: 12,
                marginTop: 4,
              }}
            >
              {neteaseLoggedIn ? (
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <span>
                    🎵 已登录: <Tag color="green">{neteaseNickname}</Tag>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      (VIP歌曲可下载)
                    </Typography.Text>
                  </span>
                  <Button size="small" danger onClick={handleLogout}>登出</Button>
                </div>
              ) : (
                <div>
                  <Typography.Text strong style={{ fontSize: 13 }}>
                    🔐 登录网易云（下载VIP歌曲）
                  </Typography.Text>
                  <div style={{ marginTop: 8 }}>
                    <Space style={{ marginBottom: 8 }}>
                      <Button
                        size="small"
                        type={loginMode === 'phone' ? 'primary' : 'default'}
                        onClick={() => setLoginMode('phone')}
                      >
                        手机号登录
                      </Button>
                      <Button
                        size="small"
                        type={loginMode === 'cookie' ? 'primary' : 'default'}
                        onClick={() => setLoginMode('cookie')}
                      >
                        粘贴Cookie
                      </Button>
                    </Space>
                    {loginMode === 'phone' ? (
                      <Space direction="vertical" style={{ width: '100%' }}>
                        <Input
                          size="small"
                          placeholder="手机号"
                          value={loginPhone}
                          onChange={(e) => setLoginPhone(e.target.value)}
                        />
                        <Input.Password
                          size="small"
                          placeholder="密码"
                          value={loginPassword}
                          onChange={(e) => setLoginPassword(e.target.value)}
                          onPressEnter={handleLogin}
                        />
                      </Space>
                    ) : (
                      <div>
                        <Input.TextArea
                          size="small"
                          rows={2}
                          placeholder="从浏览器复制 Cookie: MUSIC_U=xxx; __csrf=xxx; ..."
                          value={loginCookie}
                          onChange={(e) => setLoginCookie(e.target.value)}
                        />
                        <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                          打开 music.163.com 登录后，F12 → Application → Cookies → 复制 MUSIC_U 等关键字段
                        </Typography.Text>
                      </div>
                    )}
                    <Button
                      size="small"
                      type="primary"
                      loading={loginLoading}
                      onClick={handleLogin}
                      style={{ marginTop: 8 }}
                      disabled={
                        loginMode === 'phone'
                          ? !loginPhone || !loginPassword
                          : !loginCookie.trim()
                      }
                    >
                      登录
                    </Button>
                  </div>
                </div>
              )}
            </div>
            )}
            {searchSrc === 'kuwo' && (
              <Typography.Text
                type="secondary"
                style={{
                  fontSize: 12,
                  borderTop: '1px solid #f0f0f0',
                  paddingTop: 12,
                  marginTop: 4,
                  display: 'block',
                }}
              >
                🎵 酷我音乐免登录，标「免费」的歌曲可直接下载完整音频；「付费」歌曲请改用网易云源
              </Typography.Text>
            )}
          </Space>
        ) : (
          <div>
            <div style={{ marginBottom: 12, display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <Button
                size="small"
                onClick={() =>
                  setSelectedMetaKeys(
                    // 已入库（有音频）和不可下载（需VIP/仅试听/无版权）的自动排除
                    searchResults
                      .filter(
                        (m) =>
                          !m.local_match?.has_audio &&
                          !['vip', 'trial', 'unavailable'].includes(m.playability?.status || '')
                      )
                      .map((m) => `${m.source}:${m.source_id}`)
                  )
                }
              >
                全选
              </Button>
              <Button size="small" onClick={() => setSelectedMetaKeys([])}>
                取消全选
              </Button>
              <Typography.Text type="secondary" style={{ lineHeight: '24px' }}>
                已选 {selectedMetaKeys.length} / {searchResults.length} 首
              </Typography.Text>
              {searchResults.some((m) => m.local_match?.has_audio) && (
                <Typography.Text type="warning" style={{ lineHeight: '24px', fontSize: 12 }}>
                  🎧 {searchResults.filter((m) => m.local_match?.has_audio).length} 首已入库（试听的是本地音频），全选时已自动排除
                </Typography.Text>
              )}
              {searchResults.some((m) => ['vip', 'trial', 'unavailable'].includes(m.playability?.status || '')) && (
                <Typography.Text type="warning" style={{ lineHeight: '24px', fontSize: 12 }}>
                  🚫 {searchResults.filter((m) => ['vip', 'trial', 'unavailable'].includes(m.playability?.status || '')).length} 首当前账号不可下载（见「类型」标记），全选时已自动排除
                </Typography.Text>
              )}
            </div>
            <Table<SongMeta>
              rowKey={(r) => `${r.source}:${r.source_id}`}
              dataSource={searchResults}
              size="small"
              scroll={{ y: 400 }}
              pagination={false}
              rowSelection={{
                selectedRowKeys: selectedMetaKeys,
                onChange: (keys) => setSelectedMetaKeys(keys as string[]),
                // 再次搜索后结果集替换，保留之前勾选（可跨搜索累计下载）
                preserveSelectedRowKeys: true,
                // 预检判定不可下载的（仅试听/无版权）直接禁选
                getCheckboxProps: (r) => ({
                  disabled: ['trial', 'unavailable'].includes(r.playability?.status || ''),
                }),
              }}
              columns={[
                {
                  title: '试听', width: 55, align: 'center' as const,
                  render: (_: any, r: SongMeta) => {
                    const key = `${r.source}:${r.source_id}`;
                    const loading = previewLoadingKey === key;
                    const playing = previewPlayingKey === key;
                    const isLocal = !!r.local_match?.has_audio;
                    return (
                      <Tooltip title={isLocal ? '试听本地已入库音频' : '在线试听'}>
                        <Button
                          type="text"
                          size="small"
                          loading={loading}
                          icon={playing ? <PauseCircleOutlined /> : <PlayCircleOutlined />}
                          style={{ color: playing ? '#1677ff' : undefined, fontSize: 18 }}
                          onClick={() => handlePreviewPlay(r)}
                        />
                      </Tooltip>
                    );
                  },
                },
                {
                  title: '标题', dataIndex: 'title', ellipsis: true, width: 190,
                  render: (v: string, r: SongMeta) => {
                    const lm = r.local_match;
                    if (!lm) return v;
                    const sameTitle =
                      lm.title.replace(/\s+/g, '').toLowerCase() === v.replace(/\s+/g, '').toLowerCase();
                    const matchLabel =
                      lm.match === 'fuzzy' ? '标题相似' : lm.match === 'title' ? '同名' : '同一首歌';
                    const tip = lm.has_audio
                      ? `已入库：${lm.title}${lm.artist ? ` - ${lm.artist}` : ''}（${SOURCE_LABELS[lm.source] || lm.source}，${matchLabel}），点击左侧按钮试听本地音频`
                      : `曲库中已有该歌记录（${lm.title}，状态：${lm.status === 'pending' ? '待下载' : '下载失败'}），重新下载会复用该记录`;
                    return (
                      <Space size={4} style={{ maxWidth: '100%' }}>
                        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {v}
                        </span>
                        <Tooltip title={sameTitle ? tip : `${tip}；本地标题与搜索结果不完全一致，请确认是否同一首`}>
                          <Tag color={lm.has_audio ? 'green' : 'orange'} style={{ marginInlineEnd: 0 }}>
                            {lm.has_audio ? '已入库' : '曾入库'}
                          </Tag>
                        </Tooltip>
                      </Space>
                    );
                  },
                },
                { title: '歌手', dataIndex: 'artist', width: 100, ellipsis: true },
                { title: '专辑', dataIndex: 'album', width: 100, ellipsis: true },
                {
                  title: '时长', width: 70,
                  render: (_, r) =>
                    r.duration
                      ? `${Math.floor(r.duration / 60)}:${String(Math.round(r.duration % 60)).padStart(2, '0')}`
                      : '-',
                },
                {
                  title: '类型', width: 76,
                  render: (_: any, r: SongMeta) => {
                    // 网易云：可播放性预检结果（搜索阶段批量判定）
                    const p = r.playability;
                    if (p) {
                      const cfg: Record<string, { color: string; label: string }> = {
                        ok: { color: 'green', label: '可下载' },
                        vip: { color: 'orange', label: '需VIP' },
                        trial: { color: 'red', label: '仅试听' },
                        unavailable: { color: 'default', label: '无版权' },
                      };
                      const c = cfg[p.status] || { color: 'default', label: '-' };
                      return (
                        <Tooltip title={p.message || c.label}>
                          <Tag color={c.color} style={{ marginInlineEnd: 0 }}>{c.label}</Tag>
                        </Tooltip>
                      );
                    }
                    // 酷我：沿用搜索返回的 pay/free 标记
                    if (r.tags?.includes('free')) return <Tag color="green">免费</Tag>;
                    if (r.tags?.includes('pay')) return <Tag color="orange">付费</Tag>;
                    return <Typography.Text type="secondary" style={{ fontSize: 12 }}>-</Typography.Text>;
                  },
                },
                {
                  title: '热度', dataIndex: 'heat', width: 60,
                  sorter: (a, b) => a.heat - b.heat,
                },
              ]}
            />
          </div>
        )}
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
            ℹ️ 已有同规格（宽高比+模式）就绪片段的歌曲会自动跳过；
            要换模板重渲需先删旧片段，或到「片段」页单首重做。
          </Typography.Text>
          <br />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            🎵 「截取高潮」检测模式由后端 .env 的 CHORUS_DETECT_MODE 决定
            （energy=能量法 / llm=LLM 语义判断，需配 LLM_API_KEY）。
          </Typography.Text>
        </Form>
      </Modal>

      {/* 隐藏的 audio 元素（曲库播放器） */}
      <audio
        ref={audioRef}
        onPlay={() => setIsPlaying(true)}
        onPause={() => setIsPlaying(false)}
        onTimeUpdate={(e) => setCurrentTime((e.target as HTMLAudioElement).currentTime)}
        onLoadedMetadata={(e) => {
          const el = e.target as HTMLAudioElement;
          if (el.duration && isFinite(el.duration)) {
            setDuration(el.duration);
          }
        }}
        onEnded={() => {
          setIsPlaying(false);
        }}
        onError={() => {
          setIsPlaying(false);
          message.error('音频加载失败，文件可能已损坏或不存在');
        }}
      />

      {/* 隐藏的 audio 元素（搜索结果试听） */}
      <audio
        ref={previewAudioRef}
        onEnded={() => setPreviewPlayingKey(null)}
        onPause={() => setPreviewPlayingKey(null)}
        onError={() => {
          setPreviewPlayingKey(null);
          setPreviewLoadingKey(null);
          message.error('试听加载失败，该歌曲可能无版权');
        }}
      />

      {/* 底部播放器 — 参考网易云布局 */}
      {playingSong && (
        <div
          style={{
            position: 'fixed',
            left: 0,
            right: 0,
            bottom: 0,
            background: '#fafafa',
            borderTop: '1px solid #ebebeb',
            padding: 0,
            zIndex: 100,
            boxShadow: '0 -2px 12px rgba(0,0,0,0.08)',
          }}
        >
          {/* 进度条 — 横跨整个顶部，紧贴顶端 */}
          <div
            style={{
              position: 'relative',
              width: '100%',
              padding: 0,
              margin: 0,
            }}
          >
            <Slider
              min={0}
              max={duration || 100}
              step={0.1}
              value={currentTime}
              tooltip={{ formatter: (v) => fmtTime(v ?? 0), placement: 'top' }}
              onChange={onSeek}
              styles={{
                root: { padding: 0, margin: 0 },
                track: { background: '#1677ff' },
                rail: { background: '#e8e8e8' },
                handle: {
                  width: 10,
                  height: 10,
                  insetBlockStart: '50%',
                  opacity: isPlaying ? 1 : 0.6,
                },
              }}
              style={{
                width: '100%',
                margin: 0,
                padding: '0 0 0 0',
                height: 8,
              }}
            />
          </div>

          {/* 主体控制区 */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              padding: '10px 32px 14px 32px',
              gap: 24,
            }}
          >
            {/* 左侧：歌曲信息 */}
            <div style={{ minWidth: 240, maxWidth: 320, flexShrink: 0 }}>
              <div
                style={{
                  fontWeight: 600,
                  fontSize: 15,
                  color: '#222',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                  marginBottom: 4,
                }}
              >
                {playingSong.title}
              </div>
              <div
                style={{
                  fontSize: 13,
                  color: '#999',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {playingSong.artist || '未知歌手'}
                {playingSong.album ? ` · ${playingSong.album}` : ''}
              </div>
              <div
                style={{
                  fontSize: 11,
                  color: '#bbb',
                  marginTop: 2,
                }}
              >
                {fmtTime(currentTime)} / {fmtTime(duration)}
              </div>
            </div>

            {/* 中间：播放按钮 */}
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                gap: 12,
                flexShrink: 0,
              }}
            >
              <Button
                type="text"
                shape="circle"
                size="large"
                icon={isPlaying ? <PauseCircleOutlined style={{ fontSize: 48 }} /> : <PlayCircleOutlined style={{ fontSize: 48 }} />}
                onClick={togglePlayPause}
                style={{
                  color: '#1677ff',
                  padding: 0,
                  width: 56,
                  height: 56,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              />
            </div>

            {/* 右侧占位，让布局对称，同时把中间播放按钮顶到视觉中心 */}
            <div style={{ minWidth: 240, maxWidth: 320, flexShrink: 0, display: 'flex', alignItems: 'center', justifyContent: 'flex-end' }}>
              {/* 音量控制 */}
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <SoundOutlined style={{ color: '#888', fontSize: 18 }} />
                <div style={{ width: 120 }}>
                  <Slider
                    min={0}
                    max={1}
                    step={0.01}
                    value={volume}
                    onChange={onVolumeChange}
                    tooltip={{ formatter: (v) => `${Math.round((v ?? 0) * 100)}%` }}
                  />
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
