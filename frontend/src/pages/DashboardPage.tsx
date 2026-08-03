import { Card, Col, Row, Statistic, Typography, Alert } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { songsApi } from '@/api/songs';
import { wallpapersApi } from '@/api/wallpapers';
import { clipsApi } from '@/api/clips';
import { mixApi } from '@/api/mix';

export default function DashboardPage() {
  const songs = useQuery({ queryKey: ['songs', { page_size: 1 }], queryFn: () => songsApi.list({ page_size: 1 }) });
  const wallpapers = useQuery({ queryKey: ['wallpapers', { page_size: 1 }], queryFn: () => wallpapersApi.list({ page_size: 1 }) });
  const clips = useQuery({ queryKey: ['clips', { page_size: 1 }], queryFn: () => clipsApi.list({ page_size: 1 }) });
  const mix = useQuery({ queryKey: ['mix', { page_size: 1 }], queryFn: () => mixApi.list({ page_size: 1 }) });

  return (
    <div>
      <Typography.Title level={4} style={{ marginTop: 0 }}>
        概览
      </Typography.Title>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="当前为阶段 0 脚手架"
        description="骨架已就绪：后端 API、任务管理器、SSE 实时进度、前端管理界面均已通。阶段 1 起接入真实音乐源与 FFmpeg 合成管线。"
      />
      <Row gutter={16}>
        <Col span={6}>
          <Card>
            <Statistic title="曲库歌曲" value={songs.data?.total ?? 0} loading={songs.isLoading} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="壁纸" value={wallpapers.data?.total ?? 0} loading={wallpapers.isLoading} />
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

      <Typography.Paragraph style={{ marginTop: 24 }} type="secondary">
        快速开始：左侧「曲库」搜索/导入音乐 → 「壁纸库」准备背景 → 「片段」合成单首视频 →
        「混排」按规则编排并拼接成长视频。
      </Typography.Paragraph>
    </div>
  );
}
