import { useState, useRef, useEffect, useCallback } from 'react';
import {
  Button, Input, Layout, List, Space, Spin, Tag, Typography, App, Popconfirm, Empty, Avatar,
} from 'antd';
import {
  RobotOutlined, UserOutlined, SendOutlined, PlusOutlined,
  DeleteOutlined, StopOutlined, LoadingOutlined, CheckCircleOutlined,
  CloseCircleOutlined, ToolOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { useQuery, useQueryClient, useMutation } from '@tanstack/react-query';
import { agentApi } from '@/api/agent';
import { useAgentStream, type EventHandler } from '@/hooks/useAgentStream';
import {
  SongSelectionCard, ProgramConfirmCard, MetadataReviewCard, SimpleConfirmCard,
} from '@/components/AgentCards';
import type {
  AgentSession, AgentEvent, AgentMessage,
  SongSelectionCardData, ProgramConfirmCardData,
  MetadataReviewCardData, SimpleConfirmCardData,
} from '@/types';

const { Sider, Content } = Layout;

// ── 显示消息（统一前端展示）──
interface DisplayMessage {
  id: string;
  role: 'user' | 'assistant' | 'tool' | 'system' | 'card';
  content?: string;
  // tool
  toolName?: string;
  toolSummary?: string;
  toolSuccess?: boolean;
  // card
  cardId?: string;
  cardType?: string;
  cardData?: Record<string, unknown>;
  cardResponded?: boolean;
  // streaming text
  isStreaming?: boolean;
  // error
  isError?: boolean;
}

// ── 主组件 ──

export default function AgentPage() {
  const qc = useQueryClient();
  const { message: msgApi } = App.useApp();
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<DisplayMessage[]>([]);
  const [inputText, setInputText] = useState('');
  const [isRunning, setIsRunning] = useState(false);
  const [isWaitingCard, setIsWaitingCard] = useState(false);
  const [currentCardId, setCurrentCardId] = useState<string | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<any>(null);

  // ── 查询：会话列表 ──
  const { data: sessionsData } = useQuery({
    queryKey: ['agent-sessions'],
    queryFn: () => agentApi.list({ page_size: 100 }),
    refetchInterval: 5000,
  });
  const sessions = sessionsData?.items ?? [];

  // ── SSE 事件处理 ──
  const handleEvent: EventHandler = useCallback((event: AgentEvent) => {
    const now = Date.now().toString();
    switch (event.type) {
      case 'thinking_start':
        setMsgs((prev) => {
          // 如果最后一条是 streaming，追加；否则新建
          const last = prev[prev.length - 1];
          if (last && last.isStreaming) return prev;
          return [...prev, {
            id: `think-${now}`, role: 'assistant', content: '', isStreaming: true,
          }];
        });
        break;

      case 'thinking':
        setMsgs((prev) => {
          const idx = prev.length - 1;
          if (idx < 0 || !prev[idx].isStreaming) return prev;
          const updated = [...prev];
          updated[idx] = { ...updated[idx], content: (updated[idx].content || '') + (event.text || '') };
          return updated;
        });
        break;

      case 'thinking_done':
        setMsgs((prev) => {
          const idx = prev.length - 1;
          if (idx < 0 || !prev[idx].isStreaming) return prev;
          const updated = [...prev];
          updated[idx] = { ...updated[idx], isStreaming: false };
          return updated;
        });
        break;

      case 'message':
        setMsgs((prev) => [...prev, {
          id: `msg-${now}`, role: 'assistant', content: event.text || '',
        }]);
        break;

      case 'tool_start':
        setMsgs((prev) => [...prev, {
          id: `tool-${now}`,
          role: 'tool',
          toolName: event.tool,
          toolSummary: event.summary,
          toolSuccess: undefined,
        }]);
        break;

      case 'tool_end':
        setMsgs((prev) => {
          // 找最后一个匹配的 tool 消息更新状态
          const updated = [...prev];
          for (let i = updated.length - 1; i >= 0; i--) {
            if (updated[i].role === 'tool' && updated[i].toolName === event.tool && updated[i].toolSuccess === undefined) {
              updated[i] = { ...updated[i], toolSuccess: event.success };
              break;
            }
          }
          return updated;
        });
        break;

      case 'card':
        setMsgs((prev) => [...prev, {
          id: `card-${event.card_id || now}`,
          role: 'card',
          cardId: event.card_id,
          cardType: event.card_type,
          cardData: event.data,
        }]);
        setCurrentCardId(event.card_id || null);
        setIsWaitingCard(true);
        break;

      case 'status':
        if (event.status === 'waiting_card') {
          setIsWaitingCard(true);
        }
        break;

      case 'done':
        setIsRunning(false);
        setIsWaitingCard(false);
        if (event.program) {
          setMsgs((prev) => [...prev, {
            id: `done-${now}`,
            role: 'system',
            content: `✅ 节目单完成：${event.program!.title}`,
          }]);
        }
        break;

      case 'error':
        setIsRunning(false);
        setIsWaitingCard(false);
        setMsgs((prev) => [...prev, {
          id: `err-${now}`, role: 'system', content: `❌ ${event.error || '未知错误'}`, isError: true,
        }]);
        break;

      case 'cancelled':
        setIsRunning(false);
        setIsWaitingCard(false);
        setMsgs((prev) => [...prev, {
          id: `cancel-${now}`, role: 'system', content: '⏹ 已取消',
        }]);
        break;
    }
  }, []);

  const { connect, disconnect } = useAgentStream(handleEvent);

  // ── 选择会话 ──
  const selectSession = useCallback(async (sid: string) => {
    if (currentId === sid) return;
    setCurrentId(sid);
    setMsgs([]);
    setIsRunning(false);
    setIsWaitingCard(false);
    setCurrentCardId(null);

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
      setMsgs(history);
    } catch {
      // ignore
    }

    // 检查会话状态
    try {
      const s = await agentApi.get(sid);
      if (s.is_active) {
        setIsRunning(true);
        setIsWaitingCard(s.is_waiting_card || false);
        setCurrentCardId(s.current_card_id || null);
        connect(sid);
      }
    } catch {
      // ignore
    }
  }, [currentId, connect]);

  // ── 发送消息 ──
  const sendMut = useMutation({
    mutationFn: async () => {
      if (!inputText.trim() || !currentId) return;
      const content = inputText.trim();
      setInputText('');
      // 添加用户消息
      setMsgs((prev) => [...prev, { id: Date.now().toString(), role: 'user', content }]);
      setIsRunning(true);
      await agentApi.sendMessage(currentId, content);
      // 连接 SSE
      connect(currentId);
    },
    onError: (e: Error) => msgApi.error(e.message),
  });

  // ── 新建会话 ──
  const createMut = useMutation({
    mutationFn: async (goal: string) => {
      const res = await agentApi.create({ goal });
      return res.session;
    },
    onSuccess: (session) => {
      qc.invalidateQueries({ queryKey: ['agent-sessions'] });
      selectSession(session.id);
      msgApi.success('Agent 已启动，正在分析你的需求…');
    },
    onError: (e: Error) => msgApi.error(e.message),
  });

  // ── 卡片响应 ──
  const handleCardResponse = (cardId: string, response: Record<string, unknown>) => {
    if (!currentId) return;
    setIsWaitingCard(false);
    setCurrentCardId(null);
    // 标记卡片已响应
    setMsgs((prev) => prev.map((m) => (m.cardId === cardId ? { ...m, cardResponded: true } : m)));
    agentApi.respondCard(currentId, cardId, response as any).catch((e) => msgApi.error(e.message));
  };

  // ── 取消 ──
  const handleCancel = async () => {
    if (!currentId) return;
    await agentApi.cancel(currentId);
    disconnect();
    setIsRunning(false);
    setIsWaitingCard(false);
    qc.invalidateQueries({ queryKey: ['agent-sessions'] });
  };

  // ── 删除会话 ──
  const delMut = useMutation({
    mutationFn: (id: string) => agentApi.remove(id),
    onSuccess: () => {
      if (currentId === (delMut.variables as string)) {
        setCurrentId(null);
        setMsgs([]);
        disconnect();
      }
      qc.invalidateQueries({ queryKey: ['agent-sessions'] });
    },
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
    if (!msg.cardData || !msg.cardId) return null;
    const disabled = msg.cardResponded || !isWaitingCard;

    switch (msg.cardType) {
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
              whiteSpace: 'pre-wrap', wordBreak: 'break-word',
            }}>
              {msg.content}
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
              whiteSpace: 'pre-wrap', wordBreak: 'break-word',
            }}>
              {msg.content}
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
              const goal = prompt('输入你的视频想法：');
              if (goal?.trim()) createMut.mutate(goal.trim());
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
    </Layout>
  );
}
