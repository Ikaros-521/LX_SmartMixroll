import { useState, useRef, useEffect, useCallback } from 'react';
import {
  Button, Input, Layout, List, Space, Spin, Tag, Typography, App, Popconfirm, Empty, Avatar, Modal,
} from 'antd';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

// GFM 插件：启用表格、删除线、任务列表、自动链接等扩展语法
const REMARK_PLUGINS = [remarkGfm];
import {
  RobotOutlined, UserOutlined, SendOutlined, PlusOutlined,
  DeleteOutlined, StopOutlined, LoadingOutlined, CheckCircleOutlined,
  CloseCircleOutlined, ToolOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { useQuery, useQueryClient, useMutation } from '@tanstack/react-query';
import { agentApi } from '@/api/agent';
import { useAgentStream } from '@/hooks/useAgentStream';
import { useAgentStreamStore, type DisplayMessage } from '@/stores/agentStreamStore';
import {
  SongSelectionCard, ProgramConfirmCard, MetadataReviewCard, SimpleConfirmCard,
  ResultCard,
} from '@/components/AgentCards';
import type {
  AgentSession, AgentMessage,
  SongSelectionCardData, ProgramConfirmCardData,
  MetadataReviewCardData, SimpleConfirmCardData, ResultCardData,
} from '@/types';

const { Sider, Content } = Layout;

// ── 主组件 ──

export default function AgentPage() {
  const qc = useQueryClient();
  const { message: msgApi } = App.useApp();
  const [inputText, setInputText] = useState('');
  const [showGoalInput, setShowGoalInput] = useState(false);
  const [goalInput, setGoalInput] = useState('');
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<any>(null);

  // ── 跨页面状态（来自全局 store，切页不丢）──
  const currentId = useAgentStreamStore((s) => s.currentSessionId);
  const msgs = useAgentStreamStore((s) => s.messages);
  const isRunning = useAgentStreamStore((s) => s.isRunning);
  const isWaitingCard = useAgentStreamStore((s) => s.isWaitingCard);
  const currentCardId = useAgentStreamStore((s) => s.currentCardId);
  const setCurrentSession = useAgentStreamStore((s) => s.setCurrentSession);
  const setMessages = useAgentStreamStore((s) => s.setMessages);
  const appendMessage = useAgentStreamStore((s) => s.appendMessage);
  const setRunning = useAgentStreamStore((s) => s.setRunning);
  const setWaitingCard = useAgentStreamStore((s) => s.setWaitingCard);
  const markCardResponded = useAgentStreamStore((s) => s.markCardResponded);
  const resetRuntime = useAgentStreamStore((s) => s.resetRuntime);

  // ── 查询：会话列表 ──
  const { data: sessionsData } = useQuery({
    queryKey: ['agent-sessions'],
    queryFn: () => agentApi.list({ page_size: 100 }),
    refetchInterval: 5000,
  });
  const sessions = sessionsData?.items ?? [];

  // ── 全局 SSE（在 App.tsx 挂载，这里只取 connect/disconnect）──
  const { connect, disconnect } = useAgentStream();

  // ── 选择会话 ──
  const selectSession = useCallback(async (sid: string) => {
    if (currentId === sid) return;
    setCurrentSession(sid);
    resetRuntime();

    // 加载历史消息
    try {
      const res = await agentApi.listMessages(sid);
      const history: DisplayMessage[] = (res.items || []).map((m: AgentMessage) => {
        if (m.card_id && m.card_type) {
          return {
            id: m.id, role: 'card' as const,
            cardId: m.card_id, cardType: m.card_type,
            cardData: m.card_data_json ? JSON.parse(m.card_data_json) : undefined,
            cardResponded: !!m.card_response_json,
          };
        }
        if (m.role === 'tool' || m.tool_call_id) {
          return {
            id: m.id, role: 'tool' as const,
            toolName: m.tool_call_id || undefined, toolSummary: m.content || '',
            toolSuccess: m.tool_status === 'success',
          };
        }
        return {
          id: m.id, role: m.role as DisplayMessage['role'],
          content: m.content || '',
        };
      });
      setMessages(history);
    } catch {
      // ignore
    }

    // 检查会话状态：仅活跃会话才连 SSE
    try {
      const s = await agentApi.get(sid);
      if (s.is_active) {
        setRunning(true);
        setWaitingCard(s.is_waiting_card || false, s.current_card_id || null);
        connect(sid);
      }
    } catch {
      // ignore
    }
  }, [currentId, connect, setCurrentSession, resetRuntime, setMessages, setRunning, setWaitingCard]);

  // ── 发送消息 ──
  const sendMut = useMutation({
    mutationFn: async () => {
      if (!inputText.trim() || !currentId) return;
      const content = inputText.trim();
      setInputText('');
      appendMessage({ id: Date.now().toString(), role: 'user', content });
      setRunning(true);
      await agentApi.sendMessage(currentId, content);
      // 连接 SSE
      connect(currentId);
    },
    onError: (e: Error) => msgApi.error(e.message),
  });

  // ── 新建会话 ──
  const createMut = useMutation({
    mutationFn: async (goal: string) => {
      try {
        const res = await agentApi.create({ goal });
        if (!res.ok) {
          throw new Error('创建会话失败');
        }
        return res.session;
      } catch (error) {
        console.error('创建会话错误:', error);
        throw error;
      }
    },
    onSuccess: (session) => {
      console.log('会话创建成功:', session.id);
      qc.invalidateQueries({ queryKey: ['agent-sessions'] });
      selectSession(session.id);
      msgApi.success('Agent 已启动，正在分析你的需求…');
    },
    onError: (e: Error) => {
      console.error('创建会话失败:', e.message);
      msgApi.error(`创建失败: ${e.message}`);
    },
  });

  // ── 卡片响应 ──
  const handleCardResponse = (cardId: string, response: Record<string, unknown>) => {
    if (!currentId) return;
    setWaitingCard(false, null);
    markCardResponded(cardId);
    agentApi.respondCard(currentId, cardId, response as any).catch((e) => msgApi.error(e.message));
  };

  // ── 取消 ──
  const handleCancel = async () => {
    if (!currentId) return;
    await agentApi.cancel(currentId);
    disconnect();
    setRunning(false);
    setWaitingCard(false, null);
    qc.invalidateQueries({ queryKey: ['agent-sessions'] });
  };

  // ── 删除会话 ──
  const delMut = useMutation({
    mutationFn: (id: string) => agentApi.remove(id),
    onSuccess: () => {
      if (currentId === (delMut.variables as string)) {
        setCurrentSession(null);
        resetRuntime();
        disconnect();
      }
      qc.invalidateQueries({ queryKey: ['agent-sessions'] });
    },
    onError: (e: Error) => msgApi.error(`删除失败：${e.message}`),
  });

  // ── 自动滚动 ──
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [msgs]);

  // ── 键盘提交 ──
  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (currentId) sendMut.mutate();
      else if (inputText.trim()) createMut.mutate(inputText.trim());
    }
  };

  // ── 渲染 ──

  const renderCard = (msg: DisplayMessage) => {
    if (!msg.cardData) return null;
    const disabled = msg.cardResponded || !isWaitingCard;

    switch (msg.cardType) {
      case 'result':
        // 纯展示型卡片，无需交互，不依赖 cardId
        return <ResultCard data={msg.cardData as unknown as ResultCardData} />;
      case 'song_selection':
        return (
          <SongSelectionCard
            data={msg.cardData as unknown as SongSelectionCardData}
            disabled={disabled}
            onConfirm={(selected) => handleCardResponse(msg.cardId!, {
              action: 'select',
              selected: selected.map((s) => s.source_id),
            })}
            onCancel={() => handleCardResponse(msg.cardId!, { action: 'cancel' })}
          />
        );
      case 'program_confirm':
        return (
          <ProgramConfirmCard
            data={msg.cardData as unknown as ProgramConfirmCardData}
            disabled={disabled}
            onConfirm={() => handleCardResponse(msg.cardId!, { action: 'confirm' })}
            onCancel={() => handleCardResponse(msg.cardId!, { action: 'cancel' })}
          />
        );
      case 'metadata_review':
        return (
          <MetadataReviewCard
            data={msg.cardData as unknown as MetadataReviewCardData}
            disabled={disabled}
            onConfirm={(edits) => handleCardResponse(msg.cardId!, { action: 'confirm', edits })}
            onCancel={() => handleCardResponse(msg.cardId!, { action: 'cancel' })}
          />
        );
      case 'simple_confirm':
        return (
          <SimpleConfirmCard
            data={msg.cardData as unknown as SimpleConfirmCardData}
            disabled={disabled}
            onConfirm={() => handleCardResponse(msg.cardId!, { action: 'confirm' })}
            onCancel={() => handleCardResponse(msg.cardId!, { action: 'cancel' })}
          />
        );
      default:
        return (
          <div style={{ padding: 8, background: '#fafafa', borderRadius: 8 }}>
            <Typography.Text type="secondary">未知卡片类型: {msg.cardType}</Typography.Text>
          </div>
        );
    }
  };

  const renderBubble = (msg: DisplayMessage) => {
    switch (msg.role) {
      case 'user':
        return (
          <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 12 }}>
            <div style={{
              maxWidth: '70%', background: '#5b6cff', color: '#fff',
              borderRadius: '12px 12px 4px 12px', padding: '8px 14px',
              wordBreak: 'break-word',
            }}>
              <div className="chat-markdown user-bubble">
                <ReactMarkdown remarkPlugins={REMARK_PLUGINS}>{msg.content || ''}</ReactMarkdown>
              </div>
            </div>
            <Avatar icon={<UserOutlined />} size={28} style={{ marginLeft: 8, flexShrink: 0 }} />
          </div>
        );

      case 'assistant':
        return (
          <div style={{ display: 'flex', marginBottom: 12 }}>
            <Avatar
              icon={<RobotOutlined />}
              size={28}
              style={{ marginRight: 8, flexShrink: 0, background: '#52c41a' }}
            />
            <div style={{
              maxWidth: '75%', background: '#f5f5f5',
              borderRadius: '12px 12px 12px 4px', padding: '8px 14px',
              wordBreak: 'break-word',
            }}>
              <div className="chat-markdown">
                <ReactMarkdown remarkPlugins={REMARK_PLUGINS}>{msg.content || ''}</ReactMarkdown>
              </div>
              {msg.isStreaming && <LoadingOutlined style={{ marginLeft: 4, color: '#999' }} />}
            </div>
          </div>
        );

      case 'tool':
        return (
          <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 8 }}>
            <div style={{
              display: 'inline-flex', alignItems: 'center', gap: 6,
              background: msg.toolSuccess === undefined ? '#e6f7ff' :
                msg.toolSuccess ? '#f6ffed' : '#fff2f0',
              border: `1px solid ${msg.toolSuccess === undefined ? '#91d5ff' :
                msg.toolSuccess ? '#b7eb8f' : '#ffccc7'}`,
              borderRadius: 16, padding: '4px 14px', fontSize: 13,
            }}>
              <ToolOutlined />
              <span>{msg.toolSummary || msg.toolName}</span>
              {msg.toolSuccess === undefined && <Spin size="small" />}
              {msg.toolSuccess === true && <CheckCircleOutlined style={{ color: '#52c41a' }} />}
              {msg.toolSuccess === false && <CloseCircleOutlined style={{ color: '#ff4d4f' }} />}
            </div>
          </div>
        );

      case 'card':
        return (
          <div style={{ display: 'flex', marginBottom: 12 }}>
            <Avatar
              icon={<RobotOutlined />}
              size={28}
              style={{ marginRight: 8, flexShrink: 0, background: '#faad14' }}
            />
            <div style={{ maxWidth: '100%' }}>
              {renderCard(msg)}
            </div>
          </div>
        );

      case 'system':
        return (
          <div style={{ textAlign: 'center', marginBottom: 8 }}>
            <Typography.Text
              type={msg.isError ? 'danger' : 'secondary'}
              style={{ fontSize: 13 }}
            >
              {msg.content}
            </Typography.Text>
          </div>
        );

      default:
        return null;
    }
  };

  const selectedSession = sessions.find((s) => s.id === currentId);

  return (
    <Layout style={{ height: 'calc(100vh - 160px)', background: '#fff' }}>
      {/* ── 左侧会话列表 ── */}
      <Sider
        width={260}
        style={{
          background: '#fafafa', borderRight: '1px solid #f0f0f0',
          overflow: 'auto', padding: 12,
        }}
      >
        <div style={{ marginBottom: 12 }}>
          <Button
            type="primary" block icon={<PlusOutlined />}
            onClick={() => {
              console.log('新建会话按钮被点击');
              setShowGoalInput(true);
              setGoalInput('');
            }}
            loading={createMut.isPending}
          >
            新建对话
          </Button>
        </div>

        {sessions.length === 0 ? (
          <Empty description="暂无对话" image={Empty.PRESENTED_IMAGE_SIMPLE} />
        ) : (
          <List
            dataSource={sessions}
            renderItem={(s: AgentSession) => {
              const active = s.id === currentId;
              const statusTag = s.status === 'running' || s.status === 'waiting_card'
                ? <Tag color="processing" style={{ fontSize: 10 }}>进行中</Tag>
                : s.status === 'done' ? <Tag color="success" style={{ fontSize: 10 }}>完成</Tag>
                : s.status === 'error' ? <Tag color="error" style={{ fontSize: 10 }}>失败</Tag>
                : null;
              return (
                <div
                  key={s.id}
                  onClick={() => selectSession(s.id)}
                  style={{
                    padding: '10px 12px', marginBottom: 4, borderRadius: 8,
                    cursor: 'pointer',
                    background: active ? '#e6f7ff' : '#fff',
                    border: active ? '1px solid #91d5ff' : '1px solid transparent',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <Typography.Text
                      ellipsis
                      strong={active}
                      style={{ fontSize: 13, flex: 1 }}
                    >
                      {s.title || s.goal?.slice(0, 30) || '新对话'}
                    </Typography.Text>
                    <Popconfirm
                      title="删除此对话？"
                      onConfirm={(e) => { e?.stopPropagation(); delMut.mutate(s.id); }}
                      onCancel={(e) => e?.stopPropagation()}
                    >
                      <Button
                        type="text" size="small" danger
                        icon={<DeleteOutlined />}
                        onClick={(e) => e.stopPropagation()}
                      />
                    </Popconfirm>
                  </div>
                  <div style={{ marginTop: 2 }}>
                    {statusTag}
                    <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                      {s.created_at ? new Date(s.created_at).toLocaleDateString() : ''}
                    </Typography.Text>
                  </div>
                </div>
              );
            }}
          />
        )}
      </Sider>

      {/* ── 右侧聊天区域 ── */}
      <Content style={{ display: 'flex', flexDirection: 'column', background: '#fff' }}>
        {/* 消息列表 */}
        <div style={{ flex: 1, overflow: 'auto', padding: '16px 24px' }}>
          {!currentId ? (
            <div style={{
              display: 'flex', flexDirection: 'column', alignItems: 'center',
              justifyContent: 'center', height: '100%', color: '#999',
            }}>
              <RobotOutlined style={{ fontSize: 64, marginBottom: 16, color: '#d9d9d9' }} />
              <Typography.Title level={4} type="secondary">AI 视频导演</Typography.Title>
              <Typography.Text type="secondary">
                在下方输入你的视频想法，例如：
              </Typography.Text>
              <div style={{ marginTop: 12, color: '#999', fontSize: 13 }}>
                <div>• 用周杰伦最热门的 9 首歌做一期 16:9 混剪</div>
                <div>• 搜一下最近热歌榜前十，出一期竖屏合集</div>
                <div>• 从曲库选 5 首古风歌曲做个长视频</div>
              </div>
            </div>
          ) : (
            <>
              {/* 会话标题 */}
              {selectedSession && (
                <div style={{
                  padding: '8px 0 16px', borderBottom: '1px solid #f0f0f0', marginBottom: 8,
                }}>
                  <Typography.Text strong>{selectedSession.title || selectedSession.goal}</Typography.Text>
                </div>
              )}
              {msgs.map((msg) => (
                <div key={msg.id}>{renderBubble(msg)}</div>
              ))}
              <div ref={messagesEndRef} />
            </>
          )}
        </div>

        {/* 输入栏 */}
        <div style={{
          padding: '12px 24px', borderTop: '1px solid #f0f0f0',
          background: '#fafafa',
        }}>
          {currentId ? (
            <Space.Compact style={{ width: '100%' }}>
              <Input.TextArea
                ref={inputRef}
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder={isWaitingCard ? '请先处理上方的卡片…' : '输入消息，Enter 发送…'}
                rows={1}
                disabled={isWaitingCard}
                style={{ flex: 1 }}
                autoSize={{ minRows: 1, maxRows: 4 }}
              />
              {isRunning ? (
                <Button
                  danger
                  icon={<StopOutlined />}
                  onClick={handleCancel}
                >
                  停止
                </Button>
              ) : (
                <Button
                  type="primary"
                  icon={<SendOutlined />}
                  onClick={() => sendMut.mutate()}
                  loading={sendMut.isPending}
                  disabled={!inputText.trim() || isWaitingCard}
                >
                  发送
                </Button>
              )}
            </Space.Compact>
          ) : (
            <Space.Compact style={{ width: '100%' }}>
              <Input.TextArea
                ref={inputRef}
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder="描述你想做的视频，Enter 发送…"
                rows={1}
                autoSize={{ minRows: 1, maxRows: 4 }}
                style={{ flex: 1 }}
              />
              <Button
                type="primary"
                icon={<SendOutlined />}
                onClick={() => {
                  if (inputText.trim()) createMut.mutate(inputText.trim());
                }}
                loading={createMut.isPending}
                disabled={!inputText.trim()}
              >
                开始
              </Button>
            </Space.Compact>
          )}
        </div>
      </Content>

      {/* 新建会话输入对话框 */}
      <Modal
      title="输入视频想法"
      open={showGoalInput}
      onOk={() => {
        if (goalInput.trim()) {
          console.log('开始创建会话，目标:', goalInput.trim());
          createMut.mutate(goalInput.trim());
          setShowGoalInput(false);
        }
      }}
      onCancel={() => {
        console.log('用户取消创建会话');
        setShowGoalInput(false);
        setGoalInput('');
      }}
      confirmLoading={createMut.isPending}
      okText="开始"
      cancelText="取消"
    >
      <Input.TextArea
        value={goalInput}
        onChange={(e) => setGoalInput(e.target.value)}
        placeholder="描述你想做的视频，例如：用周杰伦最热门的 9 首歌做一期 16:9 混剪"
        rows={4}
        autoFocus
      />
    </Modal>
    </Layout>
  );
}
