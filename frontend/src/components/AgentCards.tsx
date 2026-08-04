// Agent 交互卡片组件
import { useState } from 'react';
import {
  Button, Card, Checkbox, Descriptions, Input, Space, Table, Tag, Typography,
} from 'antd';
import type {
  SongCandidate, SongSelectionCardData, ProgramConfirmCardData,
  MetadataReviewCardData, SimpleConfirmCardData,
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
