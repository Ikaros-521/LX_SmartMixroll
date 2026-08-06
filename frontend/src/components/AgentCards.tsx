// Agent 交互卡片组件
import { useState } from 'react';
import {
  Button, Card, Checkbox, Descriptions, Input, Modal, Space, Table, Tag, Typography,
  Tooltip, message as antdMessage,
} from 'antd';
import {
  FolderOpenOutlined, PlayCircleOutlined, CopyOutlined, CheckCircleOutlined,
} from '@ant-design/icons';
import { useMutation } from '@tanstack/react-query';
import { systemApi } from '@/api/system';
import type {
  SongCandidate, SongSelectionCardData, ProgramConfirmCardData,
  MetadataReviewCardData, SimpleConfirmCardData, ResultCardData,
} from '@/types';

// ═══════════════════════════════════════════
// SongSelectionCard
// ═══════════════════════════════════════════

interface SongSelectionCardProps {
  data: SongSelectionCardData;
  onConfirm: (selected: SongCandidate[]) => void;
  onCancel: () => void;
  disabled?: boolean;
}

export function SongSelectionCard({ data, onConfirm, onCancel, disabled }: SongSelectionCardProps) {
  const [selected, setSelected] = useState<Set<string>>(new Set());

  const toggle = (sourceId: string) => {
    const next = new Set(selected);
    if (next.has(sourceId)) next.delete(sourceId);
    else if (next.size < data.max_select) next.add(sourceId);
    setSelected(next);
  };

  const selectedSongs = data.songs.filter((s) => selected.has(s.source_id));

  return (
    <Card
      title={`🎵 ${data.title}`}
      size="small"
      style={{ maxWidth: 580 }}
      extra={
        <Typography.Text type="secondary">
          已选 {selected.size}/{data.max_select}
        </Typography.Text>
      }
    >
      <div style={{ maxHeight: 320, overflow: 'auto', marginBottom: 12 }}>
        {data.songs.map((song) => (
          <div
            key={song.source_id}
            style={{
              padding: '6px 0', borderBottom: '1px solid #f0f0f0',
              cursor: 'pointer', opacity: selected.has(song.source_id) ? 1 : 0.7,
            }}
            onClick={() => toggle(song.source_id)}
          >
            <Checkbox checked={selected.has(song.source_id)} style={{ marginRight: 8 }} />
            <span style={{ fontWeight: 500 }}>{song.title}</span>
            <span style={{ color: '#999', marginLeft: 8 }}>— {song.artist}</span>
            <span style={{ float: 'right', color: '#999', fontSize: 12 }}>
              {(song.duration / 60).toFixed(0)}:{String(Math.floor(song.duration % 60)).padStart(2, '0')}
              {' · '}热度 {song.heat}
            </span>
          </div>
        ))}
      </div>
      <Space>
        <Button
          type="primary"
          disabled={disabled || selected.size < data.min_select}
          onClick={() => onConfirm(selectedSongs)}
        >
          确认选择 ({selected.size})
        </Button>
        <Button disabled={disabled} onClick={onCancel}>取消</Button>
      </Space>
    </Card>
  );
}

// ═══════════════════════════════════════════
// ProgramConfirmCard
// ═══════════════════════════════════════════

interface ProgramConfirmCardProps {
  data: ProgramConfirmCardData;
  onConfirm: () => void;
  onCancel: () => void;
  disabled?: boolean;
}

const STATUS_LABELS: Record<string, { label: string; color: string }> = {
  cached: { label: '已缓存', color: 'green' },
  need_download: { label: '待下载', color: 'orange' },
  downloading: { label: '下载中', color: 'blue' },
  rendering: { label: '合成中', color: 'processing' },
  ready: { label: '已就绪', color: 'green' },
  error: { label: '失败', color: 'red' },
};

export function ProgramConfirmCard({ data, onConfirm, onCancel, disabled }: ProgramConfirmCardProps) {
  const totalMin = Math.floor(data.total_duration / 60);
  const totalSec = Math.floor(data.total_duration % 60);

  return (
    <Card title={`📋 ${data.title}`} size="small" style={{ maxWidth: 580 }}>
      <Typography.Text strong style={{ fontSize: 16 }}>{data.program_name}</Typography.Text>
      <div style={{ marginTop: 8, marginBottom: 12 }}>
        {data.songs.map((song, i) => {
          const st = STATUS_LABELS[song.status] || { label: song.status, color: 'default' };
          const min = Math.floor(song.duration / 60);
          const sec = Math.floor(song.duration % 60);
          return (
            <div key={i} style={{ padding: '4px 0', borderBottom: '1px solid #f5f5f5' }}>
              <span style={{ color: '#999', marginRight: 8 }}>{i + 1}.</span>
              <span style={{ fontWeight: 500 }}>{song.title}</span>
              <span style={{ color: '#999', marginLeft: 6 }}>— {song.artist}</span>
              <span style={{ marginLeft: 12, color: '#999', fontSize: 12 }}>{min}:{String(sec).padStart(2, '0')}</span>
              <Tag color={st.color} style={{ marginLeft: 8, fontSize: 11 }}>{st.label}</Tag>
            </div>
          );
        })}
      </div>
      <Descriptions size="small" column={3} style={{ marginBottom: 12 }}>
        <Descriptions.Item label="宽高比">{data.ratio}</Descriptions.Item>
        <Descriptions.Item label="模式">{data.mode === 'full' ? '完整' : '高潮'}</Descriptions.Item>
        <Descriptions.Item label="总时长">{totalMin}分{totalSec}秒</Descriptions.Item>
      </Descriptions>
      <Space>
        <Button type="primary" disabled={disabled} onClick={onConfirm}>
          确认执行
        </Button>
        <Button disabled={disabled} onClick={onCancel}>取消</Button>
      </Space>
    </Card>
  );
}

// ═══════════════════════════════════════════
// MetadataReviewCard
// ═══════════════════════════════════════════

interface MetadataReviewCardProps {
  data: MetadataReviewCardData;
  onConfirm: (edits: MetadataReviewCardData) => void;
  onCancel: () => void;
  disabled?: boolean;
}

export function MetadataReviewCard({ data, onConfirm, onCancel, disabled }: MetadataReviewCardProps) {
  const [title, setTitle] = useState(data.title);
  const [description, setDescription] = useState(data.description);
  const [tags, setTags] = useState(data.tags.join(', '));

  return (
    <Card title="✏️ 视频元数据" size="small" style={{ maxWidth: 580 }}>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text strong>标题</Typography.Text>
        <Input value={title} onChange={(e) => setTitle(e.target.value)} style={{ marginTop: 4 }} />
      </div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text strong>简介</Typography.Text>
        <Input.TextArea
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          rows={3}
          style={{ marginTop: 4 }}
        />
      </div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text strong>标签（逗号分隔）</Typography.Text>
        <Input value={tags} onChange={(e) => setTags(e.target.value)} style={{ marginTop: 4 }} />
      </div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text strong>封面方案</Typography.Text>
        <Typography.Paragraph type="secondary" style={{ marginTop: 4 }}>
          {data.cover_prompt || '未指定'}
        </Typography.Paragraph>
      </div>
      <Space>
        <Button
          type="primary"
          disabled={disabled}
          onClick={() => onConfirm({
            ...data,
            title,
            description,
            tags: tags.split(',').map((t) => t.trim()).filter(Boolean),
          })}
        >
          确认发布
        </Button>
        <Button disabled={disabled} onClick={onCancel}>取消</Button>
      </Space>
    </Card>
  );
}

// ═══════════════════════════════════════════
// SimpleConfirmCard
// ═══════════════════════════════════════════

interface SimpleConfirmCardProps {
  data: SimpleConfirmCardData;
  onConfirm: () => void;
  onCancel: () => void;
  disabled?: boolean;
}

export function SimpleConfirmCard({ data, onConfirm, onCancel, disabled }: SimpleConfirmCardProps) {
  return (
    <Card size="small" style={{ maxWidth: 480 }}>
      <Typography.Text strong>{data.question}</Typography.Text>
      {data.detail && (
        <Typography.Paragraph type="secondary" style={{ marginTop: 4, marginBottom: 12 }}>
          {data.detail}
        </Typography.Paragraph>
      )}
      <Space style={{ marginTop: 8 }}>
        <Button type="primary" disabled={disabled} onClick={onConfirm}>确认</Button>
        <Button disabled={disabled} onClick={onCancel}>取消</Button>
      </Space>
    </Card>
  );
}

// ═══════════════════════════════════════════
// ResultCard（最终成果展示）
// ═══════════════════════════════════════════

interface ResultCardProps {
  data: ResultCardData;
}

/** 绝对本地路径 → web 可访问 URL（经 /api/v1/media/file 端点） */
function toMediaUrl(path: string | null | undefined): string | null {
  if (!path) return null;
  return '/api/v1/media/file?path=' + encodeURIComponent(path);
}

export function ResultCard({ data }: ResultCardProps) {
  const [previewOpen, setPreviewOpen] = useState(false);
  const videoUrl = toMediaUrl(data.output_path);

  const openPathMut = useMutation({
    mutationFn: (path: string) =>
      systemApi.openPath({ path, select_in_folder: true }),
    onSuccess: (r) => antdMessage.success(`已在资源管理器打开：${r.opened}`),
    onError: (e: Error) => antdMessage.error(e.message),
  });

  const copyPath = (path: string) => {
    navigator.clipboard?.writeText(path).then(
      () => antdMessage.success('路径已复制'),
      () => antdMessage.error('复制失败'),
    );
  };

  return (
    <Card
      size="small"
      style={{ maxWidth: 620, borderColor: '#d9f7be' }}
      title={
        <Space size={6}>
          <CheckCircleOutlined style={{ color: '#52c41a' }} />
          <Typography.Text strong>节目制作完成</Typography.Text>
        </Space>
      }
    >
      {/* 标题 */}
      <Typography.Title level={5} style={{ marginTop: 0, marginBottom: 4 }}>
        {data.title}
      </Typography.Title>

      {/* 简介 */}
      {data.description && (
        <Typography.Paragraph
          type="secondary"
          style={{ marginBottom: 8, whiteSpace: 'pre-wrap' }}
        >
          {data.description}
        </Typography.Paragraph>
      )}

      {/* 标签 */}
      {data.tags && data.tags.length > 0 && (
        <div style={{ marginBottom: 12 }}>
          {data.tags.map((t) => (
            <Tag key={t} style={{ marginBottom: 4 }}>{t}</Tag>
          ))}
        </div>
      )}

      {/* 节目单表格 */}
      {data.program && data.program.length > 0 && (
        <Table
          size="small"
          pagination={false}
          rowKey={(_, i) => String(i)}
          dataSource={data.program}
          style={{ marginBottom: 12 }}
          columns={[
            {
              title: '#', width: 44, dataIndex: 'no',
              render: (_, __, i) => _.no ?? i + 1,
            },
            { title: '歌曲', dataIndex: 'title' },
            { title: '歌手', dataIndex: 'artist', width: 120 },
          ]}
        />
      )}

      {/* 输出文件 + 操作 */}
      {data.output_path && (
        <Descriptions size="small" column={1} style={{ marginBottom: 8 }}>
          <Descriptions.Item label="输出文件">
            <Typography.Text
              code
              copyable={false}
              style={{ wordBreak: 'break-all', fontSize: 12 }}
            >
              {data.output_path}
            </Typography.Text>
          </Descriptions.Item>
        </Descriptions>
      )}
      <Space wrap>
        <Button
          type="primary"
          icon={<PlayCircleOutlined />}
          disabled={!videoUrl}
          onClick={() => setPreviewOpen(true)}
        >
          预览视频
        </Button>
        <Tooltip title="在资源管理器中打开（前后端需在同一台机器）">
          <Button
            icon={<FolderOpenOutlined />}
            disabled={!data.output_path}
            loading={openPathMut.isPending}
            onClick={() => data.output_path && openPathMut.mutate(data.output_path)}
          >
            打开文件夹
          </Button>
        </Tooltip>
        {data.output_path && (
          <Button
            icon={<CopyOutlined />}
            onClick={() => copyPath(data.output_path!)}
          >
            复制路径
          </Button>
        )}
      </Space>

      {/* 视频预览弹层 */}
      {previewOpen && videoUrl && (
        <Modal
          open={previewOpen}
          title={data.title}
          footer={null}
          width={860}
          onCancel={() => setPreviewOpen(false)}
          destroyOnClose
        >
          <video
            src={videoUrl}
            controls
            autoPlay
            style={{ width: '100%', maxHeight: '70vh', background: '#000' }}
          />
        </Modal>
      )}
    </Card>
  );
}
