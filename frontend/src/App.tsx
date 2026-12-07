/**
 * CogniDuo 主工作台组装层（frontend/src/App.tsx）。
 *
 * Gemini 客户端风格布局：
 * - 顶部：极简 TopBar（菜单、品牌、当前检索范围、后端健康灯、上下文开关）；
 * - 左侧：抽屉式 Sidebar（新建对话、会话搜索、重命名/删除、知识库状态卡）；
 * - 中央：宽敞阅读区（空状态提供 Gemini 蓝紫渐变问候 + 4 张一键快捷学习卡片）+ 一体化大胶囊 ChatInput；
 * - 右侧：悬浮 ContextPanel（运行状态、命中笔记来源、同步异常提醒）。
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { BookOpen, Compass, HelpCircle, Network } from 'lucide-react';
import { ChatInput } from './components/ChatInput';
import { ContextPanel } from './components/ContextPanel';
import { MessageBubble } from './components/MessageBubble';
import { Sidebar } from './components/Sidebar';
import { TopBar } from './components/TopBar';
import {
  createSessionApi,
  deleteSessionApi,
  fetchHealthApi,
  fetchSessionHistoryApi,
  fetchSessionsApi,
  fetchVaultStatusApi,
  fetchVaultTreeApi,
  renameSessionApi,
  streamChatApi,
} from './services/api';
import type {
  HealthStatus,
  Message,
  ModeOverride,
  ScopeType,
  SessionItem,
  VaultSyncStatus,
  VaultTree,
} from './types/chat';

/** 首页空对话时的 4 张一键伴学/整理快捷卡片 */
const QUICK_PROMPTS: Array<{
  title: string;
  desc: string;
  prompt: string;
  mode: ModeOverride;
  icon: 'book' | 'network' | 'quiz' | 'compass';
}> = [
  {
    title: '精读核心概念',
    desc: '提炼当前范围笔记的核心逻辑与关键术语',
    prompt: '请帮我提炼选定笔记中最核心的 3~5 个概念，并用通俗的例子解释它们之间的联系。',
    mode: 'learning',
    icon: 'book',
  },
  {
    title: '知识图谱与双链建议',
    desc: '排查孤岛节点，生成可直接落地的 [[双链]]',
    prompt: '请分析当前选定范围的知识图谱拓扑，帮我找出知识孤岛并给出具体的 Obsidian [[双向链接]] 整理建议。',
    mode: 'organize',
    icon: 'network',
  },
  {
    title: '费曼自测考考我',
    desc: '基于我的笔记出 3 道递进式理解测试题',
    prompt: '请根据我的笔记内容，由浅入深出 3 道理解型自测题考考我，先不要给答案，等我回答后再点评。',
    mode: 'learning',
    icon: 'quiz',
  },
  {
    title: '查漏补缺 & 延伸学习',
    desc: '对比笔记内容，指出盲区并联网补充前沿资料',
    prompt: '请检查我选定笔记的知识结构，指出哪些重要知识点还不够完整，并结合最新资料给出下一步学习路径。',
    mode: 'auto',
    icon: 'compass',
  },
];

export default function App() {
  // ---- 面板与主题状态 ----
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [currentSessionId, setCurrentSessionId] = useState<string>('');
  const [isSidebarOpen, setIsSidebarOpen] = useState<boolean>(false); // 半屏默认收起，给阅读区最大空间
  const [contextOpen, setContextOpen] = useState<boolean>(false);
  const [theme, setTheme] = useState<'dark' | 'light'>(
    (localStorage.getItem('theme') as 'dark' | 'light') || 'dark',
  );

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem('theme', theme);
  }, [theme]);

  // ---- 对话与系统状态 ----
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState('');
  const [sources, setSources] = useState<string[]>([]);
  const [health, setHealth] = useState<HealthStatus>({ status: 'ok' });
  const [vaultStatus, setVaultStatus] = useState<VaultSyncStatus | null>(null);

  // ---- 检索范围与模式 ----
  const [vaultTree, setVaultTree] = useState<VaultTree>({ folders: [], files: [] });
  const [scopeType, setScopeType] = useState<ScopeType>('all');
  const [selectedFolder, setSelectedFolder] = useState<string>('');
  const [selectedFile, setSelectedFile] = useState<string>('');
  const [modeOverride, setModeOverride] = useState<ModeOverride>('auto');

  const messagesEndRef = useRef<HTMLDivElement>(null);

  const switchSession = useCallback(async (sessionId: string) => {
    setCurrentSessionId(sessionId);
    setLoading(true);
    try {
      const history = await fetchSessionHistoryApi(sessionId);
      setMessages(history);
      setSources([]);
    } catch (e) {
      console.error('Failed to load history', e);
    } finally {
      setLoading(false);
    }
  }, []);

  const createNewSession = useCallback(async () => {
    try {
      const newSession = await createSessionApi();
      setSessions((prev) => [newSession, ...prev]);
      setCurrentSessionId(newSession._id);
      setMessages([]);
      setSources([]);
    } catch (e) {
      console.error('Failed to create session', e);
    }
  }, []);

  const refreshSessions = useCallback(async () => {
    try {
      const data = await fetchSessionsApi();
      setSessions(data);
    } catch (e) {
      console.error('Failed to refresh sessions', e);
    }
  }, []);

  const handleRenameSession = useCallback(async (sessionId: string, newTitle: string) => {
    try {
      const updated = await renameSessionApi(sessionId, newTitle);
      setSessions((prev) => prev.map((s) => (s._id === sessionId ? updated : s)));
    } catch (e) {
      console.error('Failed to rename session', e);
    }
  }, []);

  const handleDeleteSession = useCallback(
    async (sessionId: string) => {
      try {
        await deleteSessionApi(sessionId);
        const remain = sessions.filter((s) => s._id !== sessionId);
        setSessions(remain);
        if (currentSessionId === sessionId) {
          if (remain.length > 0) {
            await switchSession(remain[0]._id);
          } else {
            await createNewSession();
          }
        }
      } catch (e) {
        console.error('Failed to delete session', e);
      }
    },
    [createNewSession, currentSessionId, sessions, switchSession],
  );

  const refreshWorkspaceMeta = useCallback(async () => {
    try {
      const [tree, healthRes, vStatus] = await Promise.all([
        fetchVaultTreeApi(),
        fetchHealthApi(),
        fetchVaultStatusApi(),
      ]);
      setVaultTree(tree);
      setHealth(healthRes);
      setVaultStatus(vStatus);
    } catch (e) {
      console.error('Failed to refresh workspace metadata', e);
    }
  }, []);

  // 首次挂载拉取会话、目录树、服务健康与同步统计
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [sessionList, tree, healthRes, vStatus] = await Promise.all([
          fetchSessionsApi(),
          fetchVaultTreeApi(),
          fetchHealthApi(),
          fetchVaultStatusApi(),
        ]);
        if (cancelled) return;
        setVaultTree(tree);
        setHealth(healthRes);
        setVaultStatus(vStatus);
        setSessions(sessionList);

        if (sessionList.length > 0) {
          const firstId = sessionList[0]._id;
          setCurrentSessionId(firstId);
          const history = await fetchSessionHistoryApi(firstId);
          if (!cancelled) setMessages(history);
        } else {
          const created = await createSessionApi();
          if (!cancelled) {
            setSessions([created]);
            setCurrentSessionId(created._id);
            setMessages([]);
          }
        }
      } catch (e) {
        console.error('Failed to initialize workspace', e);
        if (!cancelled) setHealth({ status: 'offline' });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, loading]);

  // 统一发送逻辑（支持普通输入发送 & 点击首页快捷卡片直接发送）
  const sendMessage = async (overrideText?: string, overrideMode?: ModeOverride) => {
    const userText = (overrideText ?? input).trim();
    const activeMode = overrideMode ?? modeOverride;
    if (!userText || loading || !currentSessionId) return;

    if (overrideText === undefined) setInput('');
    if (overrideMode !== undefined) setModeOverride(overrideMode);

    setMessages((prev) => [
      ...prev,
      { role: 'user', content: userText },
      { role: 'assistant', content: '', intent: activeMode !== 'auto' ? activeMode : undefined },
    ]);
    setLoading(true);
    setStatus('正在连接 CogniDuo...');
    setSources([]);

    let accumulatedReply = '';

    try {
      await streamChatApi(
        {
          session_id: currentSessionId,
          query: userText,
          target_folder: scopeType === 'folder' ? selectedFolder : '',
          selected_files: scopeType === 'file' && selectedFile ? [selectedFile] : [],
          force_intent: activeMode === 'auto' ? null : activeMode,
          skip_retrieval: scopeType === 'none',
        },
        {
          onSources: (hitSources) => setSources(hitSources),
          onStatus: (nextStatus) => setStatus(nextStatus),
          onIntent: (detectedIntent) => {
            setMessages((prev) => {
              const updated = [...prev];
              const last = updated[updated.length - 1];
              if (last && last.role === 'assistant') {
                updated[updated.length - 1] = { ...last, intent: detectedIntent };
              }
              return updated;
            });
          },
          onText: (delta) => {
            accumulatedReply += delta;
            setStatus('');
            setMessages((prev) => {
              const updated = [...prev];
              const lastIdx = updated.length - 1;
              if (lastIdx >= 0 && updated[lastIdx].role === 'assistant') {
                updated[lastIdx] = { ...updated[lastIdx], content: accumulatedReply };
              }
              return updated;
            });
          },
        },
      );
      await refreshSessions();
    } catch (err) {
      const msg = err instanceof Error ? err.message : '服务无响应';
      setMessages((prev) => {
        const updated = [...prev];
        const lastIdx = updated.length - 1;
        if (lastIdx >= 0 && updated[lastIdx].role === 'assistant' && !updated[lastIdx].content) {
          updated[lastIdx] = { ...updated[lastIdx], content: `❌ 请求失败: ${msg}` };
          return updated;
        }
        return [...updated, { role: 'assistant', content: `❌ 请求失败: ${msg}` }];
      });
    } finally {
      setLoading(false);
      setStatus('');
    }
  };

  const renderQuickIcon = (kind: 'book' | 'network' | 'quiz' | 'compass') => {
    if (kind === 'book') return <BookOpen className="w-4 h-4 text-[var(--accent-blue)]" />;
    if (kind === 'network') return <Network className="w-4 h-4 text-[var(--accent-purple)]" />;
    if (kind === 'quiz') return <HelpCircle className="w-4 h-4 text-[var(--accent-green)]" />;
    return <Compass className="w-4 h-4 text-[var(--accent-amber)]" />;
  };

  return (
    <div className="h-screen w-full flex flex-col text-[var(--text)] overflow-hidden">
      {/* 顶部极简导航栏 */}
      <TopBar
        scopeType={scopeType}
        selectedFolder={selectedFolder}
        selectedFile={selectedFile}
        health={health}
        sourcesCount={sources.length}
        contextOpen={contextOpen}
        theme={theme}
        onToggleSidebar={() => setIsSidebarOpen((prev) => !prev)}
        onCreateSession={createNewSession}
        onRefreshVault={refreshWorkspaceMeta}
        onToggleTheme={() => setTheme((prev) => (prev === 'dark' ? 'light' : 'dark'))}
        onToggleContext={() => setContextOpen((prev) => !prev)}
      />

      {/* 左侧会话抽屉 */}
      <Sidebar
        sessions={sessions}
        currentSessionId={currentSessionId}
        isSidebarOpen={isSidebarOpen}
        vaultStatus={vaultStatus}
        onClose={() => setIsSidebarOpen(false)}
        onCreateSession={createNewSession}
        onSelectSession={(sid) => {
          if (sid !== currentSessionId || messages.length === 0) {
            switchSession(sid);
          }
        }}
        onRenameSession={handleRenameSession}
        onDeleteSession={handleDeleteSession}
      />

      {/* 中央主阅读流 */}
      <main className="flex-1 overflow-y-auto px-4 md:px-6 py-6 space-y-6">
        {messages.length === 0 ? (
          /* Gemini 风格空状态：蓝紫渐变大问候 + 4 张快捷启动卡片 */
          <div className="min-h-full max-w-3xl mx-auto flex flex-col justify-center py-8 px-1 select-none">
            <div className="mb-8">
              <h1 className="text-3xl md:text-4xl font-semibold tracking-tight gemini-gradient-text mb-2">
                你好，今天学点什么？
              </h1>
              <p className="text-sm text-[var(--text-dim)]">
                左侧翻阅笔记，右侧随时提问。支持深度伴学答疑、联网补充与 GraphRAG 双链整理。
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {QUICK_PROMPTS.map((item) => (
                <button
                  key={item.title}
                  type="button"
                  onClick={() => sendMessage(item.prompt, item.mode)}
                  className="group text-left p-4 rounded-2xl bg-[var(--surface)]/85 hover:bg-[var(--surface-2)] border border-[var(--border)]/45 hover:border-[var(--accent-blue)]/45 transition-all duration-200 flex flex-col justify-between gap-3 shadow-sm cursor-pointer"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-[13.5px] font-medium text-[var(--text-bright)]">
                      {item.title}
                    </span>
                    <div className="w-8 h-8 rounded-xl bg-[var(--surface-2)] group-hover:bg-[var(--surface)] flex items-center justify-center transition-colors">
                      {renderQuickIcon(item.icon)}
                    </div>
                  </div>
                  <p className="text-xs text-[var(--text-dim)] leading-relaxed">{item.desc}</p>
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((m, idx) => (
            <MessageBubble
              key={idx}
              message={m}
              index={idx}
              isStreamingPlaceholder={loading && idx === messages.length - 1 && m.role === 'assistant'}
              streamingStatus={status}
            />
          ))
        )}
        <div ref={messagesEndRef} />
      </main>

      {/* 底部 Gemini 一体化大胶囊输入区 */}
      <ChatInput
        input={input}
        loading={loading}
        vaultTree={vaultTree}
        scopeType={scopeType}
        selectedFolder={selectedFolder}
        selectedFile={selectedFile}
        modeOverride={modeOverride}
        onInputChange={setInput}
        onScopeTypeChange={setScopeType}
        onSelectedFolderChange={setSelectedFolder}
        onSelectedFileChange={setSelectedFile}
        onModeOverrideChange={setModeOverride}
        onSend={() => sendMessage()}
      />

      {/* 右侧悬浮上下文卡片 */}
      <ContextPanel
        open={contextOpen}
        loading={loading}
        status={status}
        sources={sources}
        vaultStatus={vaultStatus}
        onClose={() => setContextOpen(false)}
      />
    </div>
  );
}
