import { Button, Card, Col, Popconfirm, Row, Space, Tag, Typography } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { templatesApi } from '@/api/templates';
import type { Template } from '@/types';

export default function TemplatesPage() {
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({
    queryKey: ['templates'],
    queryFn: templatesApi.list,
  });

  const delMut = useMutation({
    mutationFn: (id: string) => templatesApi.remove(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['templates'] }),
  });

  return (
    <div>
      <Space className="page-toolbar">
        <Typography.Text type="secondary">
          模板定义字幕/标题/进度条位置与配色。阶段 0 提供一个内置默认模板，
          阶段 3 起支持自定义创建与编辑。
        </Typography.Text>
      </Space>

      <Row gutter={[16, 16]}>
        {(data ?? []).map((t: Template) => (
          <Col key={t.id} xs={24} md={12} lg={8}>
            <Card
              title={
                <Space>
                  {t.name}
                  {t.is_default && <Tag color="green">默认</Tag>}
                </Space>
              }
              extra={
                <Popconfirm
                  title="删除该模板？"
                  onConfirm={() => delMut.mutate(t.id)}
                  disabled={t.is_default}
                >
                  <Button type="link" danger size="small" disabled={t.is_default}>
                    删除
                  </Button>
                </Popconfirm>
              }
            >
              <Typography.Paragraph type="secondary" style={{ minHeight: 44 }}>
                {t.description || '无描述'}
              </Typography.Paragraph>
              <Space wrap>
                {t.ratios.map((r) => (
                  <Tag key={r}>{r}</Tag>
                ))}
                {t.transitions && (
                  <Tag color="blue">转场: {t.transitions.type}</Tag>
                )}
              </Space>
            </Card>
          </Col>
        ))}
        {!isLoading && (data ?? []).length === 0 && (
          <Col span={24}>
            <Typography.Text type="secondary">暂无模板</Typography.Text>
          </Col>
        )}
      </Row>
    </div>
  );
}
