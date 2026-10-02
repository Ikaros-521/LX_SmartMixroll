import { useEffect, useState } from 'react';
import {
  Button,
  Drawer,
  Input,
  Segmented,
  Select,
  Space,
  Tag,
  Typography,
  Tooltip,
  App,
  Spin,
  Empty,
  Progress,
  Alert,
} from 'antd';
import {
  DownloadOutlined,
  ReloadOutlined,
  ThunderboltOutlined,
  PictureOutlined,
  SaveOutlined,
  CloudUploadOutlined,
} from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { mixApi } from '@/api/mix';
import { publishApi } from '@/api/publish';
import { biliPublishApi } from '@/api/biliPublish';
import type { PublishAccount } from '@/api/biliPublish';
import { useJobsStore } from '@/stores/jobsStore';
import type { MixProject } from '@/types';

function mediaUrl(path: string | null | undefined): string | null {
  if (!path) return null;
  return '/api/v1/media/file?path=' + encodeURIComponent(path);
}

interface PublishDrawerProps {
  projectId: string | null;
  onClose: () => void;
}

/**
 * 发布信息抽屉：一键生成标题/简介/标签 + 一键生成横竖屏封面。
 * 任务进度通过 jobsStore（SSE）实时展示，完成后自动刷新项目数据。
 */
export default function PublishDrawer({ projectId, onClose }: PublishDrawerProps) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const jobs = useJobsStore((s) => s.jobs);

  // 当前正在追踪的两个 job_id（提交后写入，完成/失败后清除）
  const [infoJobId, setInfoJobId] = useState<string | null>(null);
  const [coverJobId, setCoverJobId] = useState<string | null>(null);

  // 拉取项目详情（含发布字段）
  const { data: project, isLoading } = useQuery({
    queryKey: ['mix', 'detail', projectId],
    queryFn: () => mixApi.get(projectId!),
    enabled: !!projectId,
    refetchInterval: (q) => (infoJobId || coverJobId ? 1500 : false),
  });

  // 编辑态（本地受控，与 project 数据同步）
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [tagsText, setTagsText] = useState('');
  // 封面每格文字模式：歌名+歌手（默认）/ 仅歌名
  const [labelMode, setLabelMode] = useState<'title_artist' | 'title'>('title_artist');

  useEffect(() => {
    if (project) {
      setTitle(project.publish_title ?? '');
      setDescription(project.publish_description ?? '');
      setTagsText((project.publish_tags ?? []).join(', '));
      setLabelMode(project.cover_label_mode === 'title' ? 'title' : 'title_artist');
    }
  }, [project?.id, project?.publish_title, project?.publish_description, project?.publish_tags, project?.cover_label_mode]);

  // 监听 job 状态：成功/失败时提示并清追踪
  const infoJob = infoJobId ? jobs[infoJobId] : undefined;
  const coverJob = coverJobId ? jobs[coverJobId] : undefined;

  useEffect(() => {
    if (infoJob && (infoJob.status === 'success' || infoJob.status === 'failed')) {
      if (infoJob.status === 'success') {
        message.success('发布文案已生成');
        qc.invalidateQueries({ queryKey: ['mix', 'detail', projectId] });
      } else {
        message.error('文案生成失败');
      }
      setInfoJobId(null);
    }
  }, [infoJob?.status]);

  useEffect(() => {
    if (coverJob && (coverJob.status === 'success' || coverJob.status === 'failed')) {
      if (coverJob.status === 'success') {
        message.success('封面已生成');
        qc.invalidateQueries({ queryKey: ['mix', 'detail', projectId] });
        qc.invalidateQueries({ queryKey: ['mix'] });
      } else {
        message.error('封面生成失败');
      }
      setCoverJobId(null);
    }
  }, [coverJob?.status]);

  const genInfoMut = useMutation({
    mutationFn: (pid: string) => publishApi.generateInfo(pid),
    onSuccess: (res) => {
      setInfoJobId(res.job_id);
      message.loading({ content: '正在生成文案…', key: 'gen-info', duration: 1 });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const genCoverMut = useMutation({
    mutationFn: (pid: string) => publishApi.generateCover(pid, labelMode),
    onSuccess: (res) => {
      setCoverJobId(res.job_id);
      message.loading({ content: '正在生成封面…', key: 'gen-cover', duration: 1 });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const saveMut = useMutation({
    mutationFn: (pid: string) =>
      publishApi.updatePublish(pid, {
        title,
        description,
        tags: tagsText.split(',').map((t) => t.trim()).filter(Boolean),
      }),
    onSuccess: () => {
      message.success('已保存');
      qc.invalidateQueries({ queryKey: ['mix', 'detail', projectId] });
      qc.invalidateQueries({ queryKey: ['mix'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const infoBusy = !!infoJobId && infoJob?.status !== 'success' && infoJob?.status !== 'failed';
  const coverBusy = !!coverJobId && coverJob?.status !== 'success' && coverJob?.status !== 'failed';
  const landscapeUrl = mediaUrl(project?.cover_landscape_path);
  const portraitUrl = mediaUrl(project?.cover_portrait_path);
  const ratio43Url = mediaUrl(project?.cover_ratio_4_3_path);

  // ── 发布到 B站 ──
  // 拉取已登录的 bilibili 账号（供选择发到哪个账号）
  const { data: biliAccounts = [] } = useQuery({
    queryKey: ['publish', 'accounts', 'bilibili'],
    queryFn: () => biliPublishApi.listAccounts('bilibili'),
    enabled: !!projectId,
  });
  const [publishJobId, setPublishJobId] = useState<string | null>(null);
  const [selectedAccount, setSelectedAccount] = useState<string>('main');

  // 默认选第一个有效账号
  useEffect(() => {
    const valid = biliAccounts.find((a) => a.login_status === 'logged_in');
    if (valid && !biliAccounts.some((a) => a.account === selectedAccount)) {
      setSelectedAccount(valid.account);
    }
  }, [biliAccounts, selectedAccount]);

  const publishJob = publishJobId ? jobs[publishJobId] : undefined;
  useEffect(() => {
    if (publishJob && (publishJob.status === 'success' || publishJob.status === 'failed')) {
      if (publishJob.status === 'success') {
        message.success('已发布到 B站');
      } else {
        message.error('发布失败，请查看任务日志');
      }
      setPublishJobId(null);
    }
  }, [publishJob?.status]);

  const publishMut = useMutation({
    mutationFn: () => biliPublishApi.createTask({
      project_id: project!.id,
      items: [{ platform: 'bilibili', account: selectedAccount }],
    }),
    onSuccess: (res) => {
      setPublishJobId(res.job_id);
      message.loading({ content: '正在发布到 B站…', key: 'publish', duration: 1 });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const publishBusy = !!publishJobId && publishJob?.status !== 'success' && publishJob?.status !== 'failed';
  const hasVideo = !!project?.output_path;
  const validBiliAccounts = biliAccounts.filter((a) => a.login_status === 'logged_in');

  return (
    <Drawer
      title="视频发布信息"
      placement="right"
      width={520}
      open={!!projectId}
      onClose={onClose}
      destroyOnClose
    >
      {isLoading || !project ? (
        <div style={{ textAlign: 'center', padding: 48 }}><Spin /></div>
      ) : (
        <div>
          <Typography.Paragraph type="secondary" style={{ marginBottom: 16 }}>
            项目：<strong>{project.name}</strong> · <Tag>{project.ratio}</Tag>
            {project.clip_count ? `${project.clip_count} 个片段` : ''}
          </Typography.Paragraph>

          {/* 文案区 */}
          <div style={{ marginBottom: 8, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <Typography.Text strong>📝 发布文案</Typography.Text>
            <Tooltip title="用 AI 根据歌单生成标题/简介/标签">
              <Button
                size="small"
                type="primary"
                ghost
                icon={<ThunderboltOutlined />}
                loading={genInfoMut.isPending || infoBusy}
                onClick={() => genInfoMut.mutate(project.id)}
              >
                一键生成
              </Button>
            </Tooltip>
          </div>
          {infoBusy && infoJob && (
            <Progress percent={Math.round((infoJob.progress ?? 0) * 100)} size="small" status="active"
              format={() => infoJob.message ?? `${Math.round((infoJob.progress ?? 0) * 100)}%`} />
          )}

          <div style={{ marginBottom: 12 }}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>标题</Typography.Text>
            <Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={80} style={{ marginTop: 2 }} placeholder="视频标题" />
          </div>
          <div style={{ marginBottom: 12 }}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>简介</Typography.Text>
            <Input.TextArea value={description} onChange={(e) => setDescription(e.target.value)} rows={4} style={{ marginTop: 2 }} placeholder="视频简介" />
          </div>
          <div style={{ marginBottom: 12 }}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>标签（逗号分隔）</Typography.Text>
            <Input value={tagsText} onChange={(e) => setTagsText(e.target.value)} style={{ marginTop: 2 }} placeholder="华语, 流行, 混剪" />
          </div>
          <Button
            icon={<SaveOutlined />}
            loading={saveMut.isPending}
            onClick={() => saveMut.mutate(project.id)}
            style={{ marginBottom: 24 }}
          >
            保存文案
          </Button>

          {/* 封面区 */}
          <div style={{ marginBottom: 8, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <Typography.Text strong>🎨 封面图</Typography.Text>
            <Space size={8}>
              <Tooltip title="每格文字：歌名+歌手（歌手为小字第二行）/ 仅歌名">
                <Segmented
                  size="small"
                  value={labelMode}
                  onChange={(v) => setLabelMode(v as 'title_artist' | 'title')}
                  options={[
                    { label: '歌名+歌手', value: 'title_artist' },
                    { label: '仅歌名', value: 'title' },
                  ]}
                />
              </Tooltip>
              <Tooltip title="截取每个片段画面，拼成 9宫格/4宫格并打上歌名（生成横屏、竖屏、4:3三版）">
                <Button
                  size="small"
                  type="primary"
                  ghost
                  icon={<PictureOutlined />}
                  loading={genCoverMut.isPending || coverBusy}
                  onClick={() => genCoverMut.mutate(project.id)}
                >
                  一键生成封面
                </Button>
              </Tooltip>
            </Space>
          </div>
          {coverBusy && coverJob && (
            <Progress percent={Math.round((coverJob.progress ?? 0) * 100)} size="small" status="active"
              format={() => coverJob.message ?? `${Math.round((coverJob.progress ?? 0) * 100)}%`} />
          )}

          {!landscapeUrl && !portraitUrl && !ratio43Url ? (
            <Empty description="尚未生成封面" image={Empty.PRESENTED_IMAGE_SIMPLE} />
          ) : (
            <Space direction="vertical" size={12} style={{ width: '100%' }}>
              {landscapeUrl && (
                <CoverBlock
                  label="横屏封面 · 1920×1080（适合 B站）"
                  src={landscapeUrl}
                />
              )}
              {portraitUrl && (
                <CoverBlock
                  label="竖屏封面 · 1080×1920（适合 抖音）"
                  src={portraitUrl}
                  portrait
                />
              )}
              {ratio43Url && (
                <CoverBlock
                  label="4:3封面 · 1440×1080（适合 B站首页推荐）"
                  src={ratio43Url}
                />
              )}
            </Space>
          )}

          {/* 发布到 B站 */}
          <div style={{ marginTop: 24, paddingTop: 16, borderTop: '1px solid #f0f0f0' }}>
            <Typography.Text strong>🚀 发布到 B站</Typography.Text>

            {!hasVideo && (
              <Alert
                type="info" showIcon banner
                style={{ marginTop: 8 }}
                message="项目尚未合成视频，无法发布"
                description="请先在「混排」页面生成视频"
              />
            )}

            {hasVideo && validBiliAccounts.length === 0 && (
              <Alert
                type="warning" showIcon banner
                style={{ marginTop: 8 }}
                message="未检测到已登录的 B站账号"
                description={
                  <>
                    请先到「发布」页面扫码登录 B站账号。
                  </>
                }
              />
            )}

            {hasVideo && validBiliAccounts.length > 0 && (
              <>
                <div style={{ marginTop: 8, marginBottom: 8 }}>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>发布账号</Typography.Text>
                  <Select
                    value={selectedAccount}
                    onChange={setSelectedAccount}
                    style={{ width: '100%', marginTop: 2 }}
                    options={validBiliAccounts.map((a) => ({
                      value: a.account,
                      label: a.display_name ? `${a.account}（${a.display_name}）` : a.account,
                    }))}
                  />
                </div>
                <Button
                  type="primary"
                  icon={<CloudUploadOutlined />}
                  loading={publishMut.isPending || publishBusy}
                  onClick={() => publishMut.mutate()}
                  block
                >
                  {publishBusy ? '发布中…' : '立即发布到 B站'}
                </Button>
                {publishBusy && publishJob && (
                  <Progress
                    percent={Math.round((publishJob.progress ?? 0) * 100)}
                    size="small" status="active"
                    style={{ marginTop: 8 }}
                    format={() => publishJob.message ?? `${Math.round((publishJob.progress ?? 0) * 100)}%`}
                  />
                )}
                <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginTop: 6 }}>
                  发布会自动上传视频、填写标题/简介/标签、上传封面并投稿。
                  涉及上传与审核，预计耗时 3~10 分钟。
                </Typography.Text>
              </>
            )}
          </div>
        </div>
      )}
    </Drawer>
  );
}

/** 单张封面展示块（缩略图 + 下载） */
function CoverBlock({
  label, src, portrait,
}: { label: string; src: string; portrait?: boolean }) {
  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>{label}</Typography.Text>
        <Space size={4}>
          <Button size="small" type="link" icon={<ReloadOutlined />} target="_blank" href={src}>查看原图</Button>
          <Button size="small" type="link" icon={<DownloadOutlined />} href={`${src}&download=true`}>下载</Button>
        </Space>
      </div>
      <img
        src={src}
        alt={label}
        style={{
          width: '100%',
          maxWidth: portrait ? 200 : '100%',
          borderRadius: 8,
          border: '1px solid #f0f0f0',
          display: 'block',
          margin: portrait ? '0 auto' : undefined,
        }}
      />
    </div>
  );
}
