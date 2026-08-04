import { Card, Col, Row, Statistic, Typography, Alert, Tag } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { songsApi } from '@/api/songs';
import { wallpapersApi } from '@/api/wallpapers';
import { clipsApi } from '@/api/clips';
import { mixApi } from '@/api/mix';
import { systemApi } from '@/api/system';

export default function DashboardPage() {
  const songs = useQuery({ queryKey: ['songs', { page_size: 1 }], queryFn: () => songsApi.list({ page_size: 1 }) });
  const wallpapers = useQuery({ queryKey: ['wallpapers', { page_size: 1 }], queryFn: () => wallpapersApi.list({ page_size: 1 }) });
  const clips = useQuery({ queryKey: ['clips', { page_size: 1 }], queryFn: () => clipsApi.list({ page_size: 1 }) });
  const mix = useQuery({ queryKey: ['mix', { page_size: 1 }], queryFn: () => mixApi.list({ page_size: 1 }) });
  const encoder = useQuery({ queryKey: ['encoder'], queryFn: systemApi.encoder });

  return (
    <div>
      <Typography.Title level={4} style={{ marginTop: 0 }}>
        概览
      </Typography.Title>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="音乐视频混排系统"
        description="完整能力：网易云在线爬取 → 单首合成（字幕/标题/进度条）→ 高潮检测 → 批量流水线 → 混排出长视频。"
      />
      <Row gutter={16}>
        <Col span={6}>
          <Card>
            <Statistic title="曲库歌曲" value={songs.data?.total ?? 0} loading={songs.isLoading} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="素材" value={wallpapers.data?.total ?? 0} loading={wallpapers.isLoading} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="已合成片段" value={clips.data?.total ?? 0} loading={clips.isLoading} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="混排项目" value={mix.data?.total ?? 0} loading={mix.isLoading} />
          </Card>
        </Col>
      </Row>

      <Card size="small" style={{ marginTop: 16 }}>
        <Typography.Text strong>视频编码器：</Typography.Text>{' '}
        {encoder.isLoading ? (
          <Typography.Text type="secondary">检测中…</Typography.Text>
        ) : encoder.data ? (
          <>
            <Tag color={encoder.data.is_hardware ? 'success' : 'default'}>
              {encoder.data.is_hardware ? '⚡ 硬件加速' : 'CPU 软件编码'}
            </Tag>
            <Typography.Text>{encoder.data.video_encoder}</Typography.Text>
            <Typography.Text type="secondary" style={{ fontSize: 12, marginLeft: 8 }}>
              {encoder.data.name} · 预设 {encoder.data.preset} · {encoder.data.reason}
            </Typography.Text>
          </>
        ) : (
          <Typography.Text type="secondary">未知</Typography.Text>
        )}
      </Card>

      <Typography.Paragraph style={{ marginTop: 24 }} type="secondary">
        快速开始：「流水线」页一键搜索N首→合成→混排，或左侧导航逐步操作。
      </Typography.Paragraph>
    </div>
  );
}
