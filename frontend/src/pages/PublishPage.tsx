import { useState } from 'react';
import {
  Alert,
  App,
  Button,
  Card,
  Col,
  Form,
  Input,
  Modal,
  Popconfirm,
  Progress,
  Row,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd';
import {
  PlusOutlined,
  ReloadOutlined,
  DeleteOutlined,
  CheckCircleOutlined,
  EditOutlined,
  VideoCameraOutlined,
  CloudUploadOutlined,
} from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { biliPublishApi } from '@/api/biliPublish';
import type { PublishAccount, PublishStatus, PublishTask } from '@/api/biliPublish';
import dayjs from 'dayjs';

const { Text, Paragraph } = Typography;

const PLATFORM_LABEL: Record<string, string> = {
  bilibili: '哔哩哔哩',
  douyin: '抖音',
  wxchannels: '视频号',
  xhs: '小红书',
  kuaishou: '快手',
};

const TASK_STATUS_MAP: Record<string, { color: string; label: string }> = {
  pending: { color: 'default', label: '排队中' },
  running: { color: 'processing', label: '发布中' },
  succeeded: { color: 'success', label: '成功' },
  failed: { color: 'error', label: '失败' },
  partial: { color: 'warning', label: '部分成功' },
  cancelled: { color: 'default', label: '已取消' },
};

export default function PublishPage() {
  const qc = useQueryClient();
  const { message, modal } = App.useApp();

  // 浏览器/平台状态
  const { data: status, isLoading: statusLoading } = useQuery({
    queryKey: ['publish', 'status'],
    queryFn: biliPublishApi.getStatus,
    refetchInterval: false,
  });

  // 账号列表
  const { data: accounts = [], isLoading: accountsLoading } = useQuery({
    queryKey: ['publish', 'accounts'],
    queryFn: () => biliPublishApi.listAccounts(),
    refetchInterval: (q) => {
      // 有 expired 状态时慢速刷新（用户可能在登录）
      const has = (q.state.data ?? []).some((a) => a.login_status === 'expired');
      return has ? 3000 : false;
    },
  });

  // 任务列表（发布中时实时刷新）
  const { data: tasks = [] } = useQuery({
    queryKey: ['publish', 'tasks'],
    queryFn: () => biliPublishApi.listTasks({ limit: 30 }),
    refetchInterval: (q) => {
      const hasActive = (q.state.data ?? []).some(
        (t) => t.status === 'running' || t.status === 'pending'
      );
      return hasActive ? 2000 : false;
    },
  });

  // ── 登录：弹窗输入账号标识后触发扫码 ──
  const [loginModalOpen, setLoginModalOpen] = useState(false);
  const [loginForm] = Form.useForm<{ platform: string; account: string }>();

  const loginMut = useMutation({
    mutationFn: ({ platform, account }: { platform: string; account: string }) =>
      biliPublishApi.login(platform, account),
    onSuccess: (res) => {
      message.success(res.message + '。请在浏览器扫码后回到这里。');
      setLoginModalOpen(false);
      loginForm.resetFields();
      // 登录是异步的（浏览器扫码需时间），延迟刷新账号列表
      setTimeout(() => qc.invalidateQueries({ queryKey: ['publish', 'accounts'] }), 3000);
    },
    onError: (e: Error) => message.error(e.message),
  });

  // ── 校验登录态 ──
  const checkMut = useMutation({
    mutationFn: ({ platform, account }: { platform: string; account: string }) =>
      biliPublishApi.checkLogin(platform, account),
    onSuccess: (res, vars) => {
      if (res.valid) {
        message.success(`${PLATFORM_LABEL[vars.platform] ?? vars.platform} · ${vars.account} 登录态有效`);
      } else {
        message.warning(`登录态已失效：${res.message ?? '请重新登录'}`);
      }
      qc.invalidateQueries({ queryKey: ['publish', 'accounts'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  // ── 删除账号 ──
  const delAccMut = useMutation({
    mutationFn: ({ platform, account }: { platform: string; account: string }) =>
      biliPublishApi.deleteAccount(platform, account),
    onSuccess: () => {
      message.success('已删除账号');
      qc.invalidateQueries({ queryKey: ['publish', 'accounts'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  // ── 重命名账号 ──
  const renameMut = useMutation({
    mutationFn: ({ platform, account, name }: { platform: string; account: string; name: string | null }) =>
      biliPublishApi.updateAccount(platform, account, name),
    onSuccess: () => {
      message.success('已更新');
      qc.invalidateQueries({ queryKey: ['publish', 'accounts'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  // ── 取消任务 ──
  const cancelTaskMut = useMutation({
    mutationFn: (id: string) => biliPublishApi.cancelTask(id),
    onSuccess: () => {
      message.success('已发送取消');
      qc.invalidateQueries({ queryKey: ['publish', 'tasks'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  // 仅展示已实现的平台（避免列一堆"暂未实现"占位）
  const implementedPlatforms = status?.platforms.filter((p) => p.implemented) ?? [];

  const onRename = (acc: PublishAccount) => {
    let next = acc.display_name ?? '';
    modal.confirm({
      title: `重命名 ${acc.platform}/${acc.account}`,
      content: (
        <Input
          defaultValue={next}
          placeholder="如：主号 / 备用号"
          onChange={(e) => { next = e.target.value; }}
          autoFocus
        />
      ),
      onOk: () => renameMut.mutate({
        platform: acc.platform,
        account: acc.account,
        name: next.trim() || null,
      }),
    });
  };

  return (
    <div>
      <Space className="page-toolbar" direction="vertical" size={4}>
        <Typography.Title level={4} style={{ margin: 0 }}>视频发布</Typography.Title>
        <Typography.Text type="secondary">
          一键将混排视频发布到 B站等平台。首次使用需扫码登录对应平台账号。
        </Typography.Text>
      </Space>

      {/* 浏览器引擎状态 */}
      <Card
        size="small"
        title={<><VideoCameraOutlined /> 浏览器引擎</>}
        loading={statusLoading}
        style={{ marginTop: 16 }}
      >
        {status && (
          <Space size="large" wrap>
            <Tag color={status.ready ? 'success' : 'error'}>
              {status.ready ? '就绪' : '未就绪'}
            </Tag>
            <Text>命中：<strong>{status.browser.label}</strong></Text>
            {status.browser.detected_proxy && (
              <Text type="secondary">检测到代理：{status.browser.detected_proxy}</Text>
            )}
            {!status.ready && (
              <Alert
                type="warning" showIcon banner
                style={{ marginTop: 8, width: '100%' }}
                message="未检测到可用浏览器引擎"
                description={
                  <>
                    请先安装 patchright 浏览器内核。本机已装 Chrome/Edge 时可自动复用；否则执行：
                    <Typography.Text code copyable style={{ marginLeft: 8 }}>
                      patchright install chromium
                    </Typography.Text>
                  </>
                }
              />
            )}
          </Space>
        )}
      </Card>

      {/* 账号管理 */}
      <Card
        size="small"
        title={<><CloudUploadOutlined /> 账号管理</>}
        style={{ marginTop: 16 }}
        extra={
          <Button
            type="primary"
            icon={<PlusOutlined />}
            disabled={!status?.ready}
            onClick={() => setLoginModalOpen(true)}
          >
            添加账号（扫码登录）
          </Button>
        }
      >
        {implementedPlatforms.length === 0 ? (
          <Text type="secondary">正在加载平台信息…</Text>
        ) : (
          <Row gutter={[16, 16]}>
            {implementedPlatforms.map((p) => {
              const accs = accounts.filter((a) => a.platform === p.platform);
              return (
                <Col key={p.platform} xs={24} md={12}>
                  <Card
                    type="inner"
                    size="small"
                    title={
                      <Space>
                        <strong>{p.label}</strong>
                        <Tag>{p.platform}</Tag>
                        {accs.length > 0 && <Tag color="blue">{accs.length} 个账号</Tag>}
                      </Space>
                    }
                  >
                    {accs.length === 0 ? (
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        尚无登录账号，点击右上角「添加账号」扫码登录
                      </Text>
                    ) : (
                      <Table<PublishAccount>
                        size="small"
                        rowKey={(r) => `${r.platform}:${r.account}`}
                        dataSource={accs}
                        pagination={false}
                        columns={[
                          {
                            title: '账号',
                            dataIndex: 'account',
                            width: 90,
                            render: (v, r) => (
                              <Space direction="vertical" size={0}>
                                <Text strong>{v}</Text>
                                {r.display_name && (
                                  <Text type="secondary" style={{ fontSize: 11 }}>{r.display_name}</Text>
                                )}
                              </Space>
                            ),
                          },
                          {
                            title: '状态',
                            dataIndex: 'login_status',
                            width: 90,
                            render: (v) => (
                              <Tag color={v === 'logged_in' ? 'success' : 'error'}>
                                {v === 'logged_in' ? '已登录' : '已失效'}
                              </Tag>
                            ),
                          },
                          {
                            title: '最近登录',
                            dataIndex: 'last_login_at',
                            width: 130,
                            render: (v) => v ? dayjs(v).format('MM-DD HH:mm') : '-',
                          },
                          {
                            title: '操作',
                            width: 140,
                            render: (_, r) => (
                              <Space size={2}>
                                <Button
                                  type="link" size="small"
                                  icon={<CheckCircleOutlined />}
                                  loading={checkMut.isPending && checkMut.variables?.account === r.account}
                                  onClick={() => checkMut.mutate({ platform: r.platform, account: r.account })}
                                >
                                  校验
                                </Button>
                                <Button
                                  type="link" size="small"
                                  icon={<EditOutlined />}
                                  onClick={() => onRename(r)}
                                />
                                <Popconfirm
                                  title={`删除账号 ${r.account}？`}
                                  description="将清除该账号的登录 cookie"
                                  onConfirm={() => delAccMut.mutate({ platform: r.platform, account: r.account })}
                                >
                                  <Button type="link" size="small" danger icon={<DeleteOutlined />} />
                                </Popconfirm>
                              </Space>
                            ),
                          },
                        ]}
                      />
                    )}
                  </Card>
                </Col>
              );
            })}
          </Row>
        )}
      </Card>

      {/* 发布任务历史 */}
      <Card
        size="small"
        title="发布任务"
        style={{ marginTop: 16 }}
        extra={
          <Button
            icon={<ReloadOutlined />}
            onClick={() => qc.invalidateQueries({ queryKey: ['publish', 'tasks'] })}
          >
            刷新
          </Button>
        }
      >
        <Table<PublishTask>
          size="small"
          rowKey="id"
          dataSource={tasks}
          pagination={{ pageSize: 10, showSizeChanger: false }}
          locale={{ emptyText: '暂无发布任务' }}
          columns={[
            {
              title: '视频', dataIndex: 'video_name', ellipsis: true,
              render: (v, r) => (
                <Space direction="vertical" size={0}>
                  <Text>{v ?? r.video_path}</Text>
                  {r.result_json?.items?.[0]?.url && (
                    <a href={r.result_json.items[0].url} target="_blank" rel="noreferrer">
                      🔗 查看作品
                    </a>
                  )}
                </Space>
              ),
            },
            {
              title: '平台', width: 120,
              render: (_, r) => {
                const it = r.items_json?.[0];
                return it ? (
                  <Space direction="vertical" size={0}>
                    <Text>{PLATFORM_LABEL[it.platform] ?? it.platform}</Text>
                    <Text type="secondary" style={{ fontSize: 11 }}>{it.account}</Text>
                  </Space>
                ) : '-';
              },
            },
            {
              title: '状态', width: 110,
              render: (_, r) => {
                const st = TASK_STATUS_MAP[r.status] ?? { color: 'default', label: r.status };
                return <Tag color={st.color}>{st.label}</Tag>;
              },
            },
            {
              title: '进度', width: 200,
              render: (_, r) => {
                // 进度来自 PublishTask.progress_pct / progress_json（后端 _on_progress 落库，2s 轮询刷新）
                const progMsg = (r.progress_json as { message?: string } | null)?.message;
                return (
                  <Space direction="vertical" size={2} style={{ width: '100%' }}>
                    <Progress percent={r.progress_pct} size="small"
                      status={r.status === 'failed' ? 'exception' : r.status === 'succeeded' ? 'success' : 'active'}
                    />
                    {progMsg && <Text type="secondary" style={{ fontSize: 11 }}>{progMsg}</Text>}
                  </Space>
                );
              },
            },
            {
              title: '时间', width: 140,
              render: (_, r) => dayjs(r.created_at).format('MM-DD HH:mm'),
            },
            {
              title: '操作', width: 100,
              render: (_, r) => (
                <Space size="small">
                  {r.running && (
                    <Popconfirm title="取消该发布任务？" onConfirm={() => cancelTaskMut.mutate(r.id)}>
                      <Button type="link" size="small" danger>取消</Button>
                    </Popconfirm>
                  )}
                  {r.log && (
                    <Button
                      type="link" size="small"
                      onClick={() => modal.info({
                        title: '任务日志',
                        width: 640,
                        content: (
                          <pre style={{
                            maxHeight: 400, overflow: 'auto',
                            background: '#1e1e1e', color: '#d4d4d4',
                            padding: 12, borderRadius: 6, fontSize: 12,
                            whiteSpace: 'pre-wrap', wordBreak: 'break-word',
                          }}>{r.log}</pre>
                        ),
                      })}
                    >
                      日志
                    </Button>
                  )}
                </Space>
              ),
            },
          ]}
        />
      </Card>

      {/* 添加账号（扫码登录）弹窗 */}
      <Modal
        title="扫码登录"
        open={loginModalOpen}
        onCancel={() => setLoginModalOpen(false)}
        onOk={() => loginForm.submit()}
        confirmLoading={loginMut.isPending}
        okText="开始登录"
        destroyOnClose
        width={440}
      >
        <Paragraph type="secondary" style={{ fontSize: 12 }}>
          点击「开始登录」后会弹出浏览器窗口，请用对应平台的 App 扫码完成登录。
          登录成功后 cookie 会自动保存，之后即可无人值守发布。
        </Paragraph>
        <Form
          form={loginForm}
          layout="vertical"
          initialValues={{ platform: 'bilibili', account: 'main' }}
          onFinish={(v) => loginMut.mutate({ platform: v.platform, account: v.account.trim() || 'main' })}
        >
          <Form.Item name="platform" label="平台" rules={[{ required: true }]}>
            <Input disabled value="bilibili" />
          </Form.Item>
          <Form.Item
            name="account"
            label="账号标识"
            extra="支持登录多个账号，用标识区分（如 main / backup / 小号）。仅限字母数字、下划线、短横线。"
            rules={[
              { required: true, message: '请输入账号标识' },
              { pattern: /^[A-Za-z0-9_-]+$/, message: '仅支持字母数字、下划线、短横线' },
            ]}
          >
            <Input placeholder="main" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
