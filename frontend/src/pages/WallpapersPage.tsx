import { useState } from 'react';
import { Button, Input, Modal, Popconfirm, Select, Space, Table, Tag, App } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { wallpapersApi } from '@/api/wallpapers';
import type { Wallpaper } from '@/types';

export default function WallpapersPage() {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [filters, setFilters] = useState<{ keyword?: string; source?: string; status?: string }>({});
  const [page, setPage] = useState(1);

  const [searchOpen, setSearchOpen] = useState(false);
  const [searchKw, setSearchKw] = useState('');
  const [searchSrc, setSearchSrc] = useState('pexels');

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

  const delMut = useMutation({
    mutationFn: (id: string) => wallpapersApi.remove(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['wallpapers'] }),
  });

  const statusTag = (s: Wallpaper['status']) => {
    const map: Record<string, string> = { pending: 'default', ready: 'success', error: 'error' };
    return <Tag color={map[s]}>{s === 'ready' ? '就绪' : s === 'pending' ? '待下载' : '错误'}</Tag>;
  };

  return (
    <div>
      <Space className="page-toolbar" wrap>
        <Input.Search
          placeholder="主题关键词"
          allowClear
          onSearch={(v) => { setFilters((f) => ({ ...f, keyword: v })); setPage(1); }}
          style={{ width: 220 }}
        />
        <Select
          placeholder="来源"
          allowClear
          style={{ width: 120 }}
          options={[
            { value: 'pexels', label: 'Pexels' },
            { value: 'pixabay', label: 'Pixabay' },
          ]}
          onChange={(v) => { setFilters((f) => ({ ...f, source: v })); setPage(1); }}
        />
        <Button type="primary" onClick={() => setSearchOpen(true)}>搜索/爬取</Button>
      </Space>

      <Table<Wallpaper>
        rowKey="id"
        loading={isLoading}
        dataSource={data?.items}
        pagination={{
          current: page, pageSize: 20, total: data?.total ?? 0,
          onChange: setPage, showTotal: (t) => `共 ${t} 条`,
        }}
        columns={[
          {
            title: '预览', width: 100, render: (_, r) =>
              r.cover_url ? (
                <img src={r.cover_url} alt="" style={{ width: 80, borderRadius: 4 }} />
              ) : (
                <Tag>无</Tag>
              ),
          },
          { title: '来源', dataIndex: 'source', width: 90, render: (s) => <Tag>{s}</Tag> },
          { title: '主题', dataIndex: 'theme', width: 120 },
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
            title: '操作', width: 100, render: (_, r) => (
              <Popconfirm title="删除该壁纸？" onConfirm={() => delMut.mutate(r.id)}>
                <Button type="link" danger size="small">删除</Button>
              </Popconfirm>
            ),
          },
        ]}
      />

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
          <Tag color="info">Key 在后端 .env 配置</Tag>
        </Space>
      </Modal>
    </div>
  );
}
