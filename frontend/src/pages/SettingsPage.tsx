import { useEffect } from 'react';
import { App, Button, Card, Form, Input, InputNumber, Select, Switch, Tooltip, Typography, Alert, Space, Divider, Modal } from 'antd';
import { QuestionCircleOutlined, SaveOutlined, UndoOutlined } from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { settingsApi, type SettingsResponse, type SettingsUpdate } from '@/api/settings';

// libx264 预设档位（从快到慢 / 质量从低到高）
const PRESET_OPTIONS = [
  'ultrafast', 'superfast', 'veryfast', 'faster', 'fast',
  'medium', 'slow', 'slower', 'veryslow',
];

export default function SettingsPage() {
  const qc = useQueryClient();
  const [form] = Form.useForm();
  const { message } = App.useApp();

  // 读取当前设置
  const { data, isLoading } = useQuery({
    queryKey: ['settings'],
    queryFn: settingsApi.get,
  });

  // 数据加载后回填表单
  useEffect(() => {
    if (!data) return;
    const values: Record<string, unknown> = {};
    for (const [key, meta] of Object.entries(data)) {
      values[key] = meta.value;
    }
    form.setFieldsValue(values);
  }, [data, form]);

  // 保存（部分更新）
  const saveMut = useMutation({
    mutationFn: (payload: SettingsUpdate) => settingsApi.update(payload),
    onSuccess: () => {
      message.success('设置已保存并生效');
      qc.invalidateQueries({ queryKey: ['settings'] });
      qc.invalidateQueries({ queryKey: ['encoder'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  // 重置
  const resetMut = useMutation({
    mutationFn: () => settingsApi.reset(),
    onSuccess: () => {
      message.success('已重置为默认值');
      qc.invalidateQueries({ queryKey: ['settings'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const handleSave = () => {
    form
      .validateFields()
      .then((values) => {
        // 只提交发生变更的字段（与原值比对），减少不必要的回写
        const patch: SettingsUpdate = {};
        for (const [key, val] of Object.entries(values)) {
          const orig = data?.[key]?.value;
          if (JSON.stringify(orig) !== JSON.stringify(val)) {
            patch[key as keyof SettingsUpdate] = val as never;
          }
        }
        if (Object.keys(patch).length === 0) {
          message.info('没有变更');
          return;
        }
        saveMut.mutate(patch);
      })
      .catch(() => message.warning('请检查表单填写'));
  };

  const handleReset = () => {
    Modal.confirm({
      title: '重置为默认值？',
      content: '所有设置项将恢复到出厂默认，此操作不可撤销。',
      okText: '重置',
      okType: 'danger',
      cancelText: '取消',
      onOk: () => resetMut.mutate(),
    });
  };

  // 取字段元信息（data 未加载时给空对象兜底）
  const meta = (key: string) => data?.[key];
  const FieldLabel = ({ k }: { k: string }) => {
    const m = meta(k);
    return (
      <Space size={4}>
        {m?.label ?? k}
        {m?.description && (
          <Tooltip title={m.description}>
            <QuestionCircleOutlined style={{ color: '#999', cursor: 'help' }} />
          </Tooltip>
        )}
      </Space>
    );
  };

  return (
    <div>
      <Typography.Title level={4} style={{ marginTop: 0 }}>
        设置
      </Typography.Title>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="修改后保存即生效（无需重启后端）"
        description="视频码率/帧率在下一次合成时生效；发布无头模式与各阶段超时在下一次发布/登录任务时生效。注：编码预设修改需重启后端才完全生效。"
      />

      <Form
        form={form}
        layout="vertical"
        disabled={isLoading || saveMut.isPending || resetMut.isPending}
        style={{ maxWidth: 720 }}
      >
        {/* ── 视频合成 ── */}
        <Card title="视频合成" size="small" style={{ marginBottom: 16 }}>
          <Form.Item
            name="video_bitrate"
            label={<FieldLabel k="video_bitrate" />}
            rules={[
              { required: true, message: '请输入码率' },
              {
                pattern: /^\d+(\.\d+)?[kKmM]$/,
                message: '格式：数字+单位，如 4500k 或 6M',
              },
            ]}
          >
            <Input placeholder={meta('video_bitrate')?.placeholder ?? '4500k'} />
          </Form.Item>

          <Form.Item name="video_preset" label={<FieldLabel k="video_preset" />}>
            <Select options={PRESET_OPTIONS.map((p) => ({ label: p, value: p }))} />
          </Form.Item>

          <Form.Item name="video_fps" label={<FieldLabel k="video_fps" />}>
            <InputNumber
              min={meta('video_fps')?.min ?? 1}
              max={meta('video_fps')?.max ?? 120}
              style={{ width: '100%' }}
              addonAfter={meta('video_fps')?.unit}
            />
          </Form.Item>
        </Card>

        {/* ── 视频发布 ── */}
        <Card title="视频发布" size="small" style={{ marginBottom: 16 }}>
          <Form.Item
            name="publish_headless"
            label={<FieldLabel k="publish_headless" />}
            valuePropName="checked"
          >
            <Switch
              checkedChildren="无头"
              unCheckedChildren="有头"
            />
          </Form.Item>

          <Divider style={{ margin: '8px 0 16px' }} />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            各阶段超时（秒）—— 遇到慢网络或大视频上传失败时调大对应项
          </Typography.Text>

          <Form.Item name="publish_timeout_goto" label={<FieldLabel k="publish_timeout_goto" />} style={{ marginTop: 12 }}>
            <InputNumber
              min={meta('publish_timeout_goto')?.min ?? 10}
              max={meta('publish_timeout_goto')?.max ?? 600}
              style={{ width: '100%' }}
              addonAfter={meta('publish_timeout_goto')?.unit}
            />
          </Form.Item>

          <Form.Item name="publish_timeout_login_scan" label={<FieldLabel k="publish_timeout_login_scan" />}>
            <InputNumber
              min={meta('publish_timeout_login_scan')?.min ?? 60}
              max={meta('publish_timeout_login_scan')?.max ?? 1800}
              style={{ width: '100%' }}
              addonAfter={meta('publish_timeout_login_scan')?.unit}
            />
          </Form.Item>

          <Form.Item name="publish_timeout_upload" label={<FieldLabel k="publish_timeout_upload" />}>
            <InputNumber
              min={meta('publish_timeout_upload')?.min ?? 60}
              max={meta('publish_timeout_upload')?.max ?? 3600}
              style={{ width: '100%' }}
              addonAfter={meta('publish_timeout_upload')?.unit}
            />
          </Form.Item>

          <Form.Item name="publish_timeout_publish_btn" label={<FieldLabel k="publish_timeout_publish_btn" />}>
            <InputNumber
              min={meta('publish_timeout_publish_btn')?.min ?? 30}
              max={meta('publish_timeout_publish_btn')?.max ?? 1800}
              style={{ width: '100%' }}
              addonAfter={meta('publish_timeout_publish_btn')?.unit}
            />
          </Form.Item>

          <Form.Item name="publish_timeout_selector" label={<FieldLabel k="publish_timeout_selector" />}>
            <InputNumber
              min={meta('publish_timeout_selector')?.min ?? 3}
              max={meta('publish_timeout_selector')?.max ?? 120}
              style={{ width: '100%' }}
              addonAfter={meta('publish_timeout_selector')?.unit}
            />
          </Form.Item>
        </Card>

        {/* ── 操作按钮 ── */}
        <Space>
          <Button
            type="primary"
            icon={<SaveOutlined />}
            loading={saveMut.isPending}
            onClick={handleSave}
          >
            保存
          </Button>
          <Button
            icon={<UndoOutlined />}
            loading={resetMut.isPending}
            onClick={handleReset}
          >
            重置默认
          </Button>
        </Space>
      </Form>
    </div>
  );
}
