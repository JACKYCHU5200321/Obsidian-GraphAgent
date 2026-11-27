/**
 * CogniDuo 主界面：Obsidian 知识库助手的双屏工作台。
 *
 * 布局：左侧会话侧边栏 + 右侧聊天主区 + 底部输入区。
 * 核心交互：发送消息 → fetch 后端 /api/chat（SSE 流式）→ 边收边渲染打字机效果。
 *
 * 后端 SSE 推送三种事件（都通过 data: JSON 传输）：
 * - {status}: 进行中状态提示（检索/思考/搜索）；
 * - {intent}: 模式徽章（学习/整理）；
 * - {text}: 答案文本片段（逐字累加）。
 */
import React, { useState, useEffect, useRef } from 'react';
import {
  Send, Sparkles, FileText, Brain, Network,
  User, RefreshCw, Layers, Copy, Check,
  PanelLeft, Plus, Trash2, MessageSquare
} from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

// 后端 FastAPI 服务地址（本地开发）
const API_BASE = "http://127.0.0.1:8000";

// 一条聊天消息
interface Message {
  role: 'user' | 'assistant';
  content: string;
  intent?: string;   // assistant 消息的模式徽章（learning/organize）
}

// vault 目录树（供前端下拉框选择检索范围）
interface VaultTree {
  folders: string[];
  files: string[];
}

// 会话列表项
interface SessionItem {
  _id: string;
  title: string;
  updated_at: number;
}

export default function App() {
  // ---- 历史会话管理状态 ----
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [currentSessionId, setCurrentSessionId] = useState<string>('');
  const [isSidebarOpen, setIsSidebarOpen] = useState<boolean>(true); // 默认展开侧栏

  // ---- 消息与输入状态 ----
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState('');   // 进行中状态提示（检索/思考/搜索）
  const [copiedCodeIdx, setCopiedCodeIdx] = useState<string | null>(null);  // 记录被复制的代码块，用于显示「已复制」反馈

  // ---- 上下文选择 ----
  const [vaultTree, setVaultTree] = useState<VaultTree>({ folders: [], files: [] });
  const [scopeType, setScopeType] = useState<'all' | 'folder' | 'file'>('all');
  const [selectedFolder, setSelectedFolder] = useState<string>('');
  const [selectedFile, setSelectedFile] = useState<string>('');
  const [modeOverride, setModeOverride] = useState<'auto' | 'learning' | 'organize'>('auto');

  // 用于「消息区自动滚到底」和「输入框自适应高度」的 DOM 引用
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // 拉取会话列表；首次加载时自动切到最新会话，没有会话则新建一个
  const fetchSessions = async () => {
    try {
      const res = await fetch(`${API_BASE}/api/sessions`);
      if (res.ok) {
        const data: SessionItem[] = await res.json();
        setSessions(data);
        if (data.length > 0 && !currentSessionId) {
          switchSession(data[0]._id);
        } else if (data.length === 0) {
          createNewSession();
        }
      }
    } catch (e) {
      console.error("Failed to load sessions", e);
    }
  };

  // 新建会话：POST 后把新会话插到列表最前面并切换过去
  const createNewSession = async () => {
    try {
      const res = await fetch(`${API_BASE}/api/sessions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: "新建知识会话" })
      });
      if (res.ok) {
        const newSession = await res.json();
        setSessions(prev => [newSession, ...prev]);
        setCurrentSessionId(newSession._id);
        setMessages([]);
      }
    } catch (e) {
      console.error("Failed to create session", e);
    }
  };

  // 切换会话并加载其历史消息
  const switchSession = async (sessionId: string) => {
    if (sessionId === currentSessionId && messages.length > 0) return;  // 已是当前会话且有内容，直接返回
    setCurrentSessionId(sessionId);
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/sessions/${sessionId}/history`);
      if (res.ok) {
        const history = await res.json();
        setMessages(history);
      }
    } catch (e) {
      console.error("Failed to load history", e);
    } finally {
      setLoading(false);
    }
  };

  // 删除会话；若删的是当前会话，自动切到剩余的第一个（没有则新建）
  const deleteSession = async (e: React.MouseEvent, sessionId: string) => {
    e.stopPropagation();  // 防止触发外层 div 的切换会话 onClick
    try {
      await fetch(`${API_BASE}/api/sessions/${sessionId}`, { method: 'DELETE' });
      const remain = sessions.filter(s => s._id !== sessionId);
      setSessions(remain);
      if (currentSessionId === sessionId) {
        if (remain.length > 0) {
          switchSession(remain[0]._id);
        } else {
          createNewSession();
        }
      }
    } catch (e) {
      console.error("Failed to delete session", e);
    }
  };

  // 拉取 vault 目录树（文件夹 + 文件列表）
  const fetchVaultTree = async () => {
    try {
      const res = await fetch(`${API_BASE}/api/vault-tree`);
      if (res.ok) {
        const data = await res.json();
        setVaultTree(data);
      }
    } catch (e) {
      console.error("Failed to load vault tree", e);
    }
  };

  // 组件挂载时：拉一次会话列表 + 目录树
  useEffect(() => {
    fetchSessions();
    fetchVaultTree();
  }, []);

  // 消息或 loading 变化时：平滑滚动到底部
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, loading]);

  // 输入框自适应高度：随内容增高，最高 180px
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
      const scrollHeight = textareaRef.current.scrollHeight;
      textareaRef.current.style.height = `${Math.min(scrollHeight, 180)}px`;
    }
  }, [input]);

  // 预处理 Markdown：修正后端流式输出里常见的换行/表格/标题格式问题，交给 ReactMarkdown 渲染
  const preprocessMarkdown = (raw: string) => {
    if (!raw) return "";
    let text = raw.replace(/[ \t]+$/gm, '');                       // 去掉行尾空格
    if (text.includes('\\n') && !text.includes('\n')) {
      text = text.replace(/\\n/g, '\n');                           // 字面量 \n 转成真换行
    }
    text = text.replace(/([^\n|])\n(\s*\|)/g, '$1\n\n$2');          // 表格前补空行
    text = text.replace(/([^\n])\n(#{1,6} )/g, '$1\n\n$2');         // 标题前补空行
    return text;
  };

  // 复制代码块，并在 2 秒内显示「已复制」反馈
  const handleCopyCode = (codeText: string, key: string) => {
    navigator.clipboard.writeText(codeText);
    setCopiedCodeIdx(key);
    setTimeout(() => setCopiedCodeIdx(null), 2000);
  };

  // 记录当前哪一条消息被复制了（用于显示反馈）
  const [copiedMsgIdx, setCopiedMsgIdx] = useState<number | null>(null);

  // 复制整条回答
  const handleCopyMessage = (content: string, idx: number) => {
    navigator.clipboard.writeText(content);
    setCopiedMsgIdx(idx);
    setTimeout(() => setCopiedMsgIdx(null), 2000);
  };

  // 把 Markdown 里的 [[笔记名]] 双链渲染成 Obsidian 风格的紫色徽章（递归处理 ReactNode）
  const formatObsidianLinks = (node: React.ReactNode): React.ReactNode => {
    if (typeof node === 'string') {
      const parts = node.split(/(\[\[.*?\]\])/g);   // 按双链语法切分，保留分隔符
      return parts.map((part, index) => {
        if (part.startsWith('[[') && part.endsWith(']]')) {
          const title = part.slice(2, -2);
          return (
            <span
              key={index}
              className="inline-flex items-center gap-1 px-2 py-0.5 my-0.5 rounded-full text-xs font-medium bg-[#282a2c] text-[#a8c7fa] border border-[#444746]/40 hover:bg-[#333537] transition-colors cursor-pointer"
            >
              <FileText className="w-3 h-3 text-[#a8c7fa]" />
              {title}
            </span>
          );
        }
        return part;
      });
    }
    if (Array.isArray(node)) {
      return node.map((child, idx) => (
        <React.Fragment key={idx}>{formatObsidianLinks(child)}</React.Fragment>
      ));
    }
    return node;
  };

  // 发送消息：组装 payload → 先把用户消息和空的 assistant 占位插进去 → fetch SSE 流 → 边收边更新
  const handleSend = async () => {
    if (!input.trim() || loading || !currentSessionId) return;

    const userText = input;
    setInput('');
    if (textareaRef.current) textareaRef.current.style.height = 'auto';

    // 组装请求：检索范围（文件夹/文件）+ 手动指定模式（auto 时不传）
    const payload = {
      session_id: currentSessionId,
      query: userText,
      target_folder: scopeType === 'folder' ? selectedFolder : "",
      selected_files: scopeType === 'file' && selectedFile ? [selectedFile] : [],
      force_intent: modeOverride === 'auto' ? null : modeOverride
    };

    // 先插入用户消息 + 空的 assistant 占位（后续用流式内容填充它）
    setMessages(prev => [
      ...prev,
      { role: 'user', content: userText },
      { role: 'assistant', content: '', intent: modeOverride !== 'auto' ? modeOverride : undefined }
    ]);
    setLoading(true);
    setStatus('');

    try {
      const response = await fetch(`${API_BASE}/api/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });

      if (!response.body) throw new Error("No readable stream");

      // 手动读取 SSE 流（fetch + ReadableStream），逐行解析 data 字段
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";          // 缓冲区：SSE 按「行」分帧，可能跨 chunk 断行，需缓冲
      let accumulatedReply = ""; // 累加答案文本（流式按小块推送）

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');   // 按行切
        buffer = lines.pop() || "";         // 最后一行可能不完整，留回 buffer 等下一块续上

        for (const line of lines) {
          if (line.startsWith('data: ')) {  // SSE 的 data 字段
            const dataStr = line.slice(6).trim();
            if (!dataStr) continue;

            try {
              const parsed = JSON.parse(dataStr);
              if (parsed.status) {          // 状态事件 → 更新进行中提示
                setStatus(parsed.status);
                continue;
              }
              if (parsed.intent) {          // meta 事件 → 更新模式徽章
                setMessages(prev => {
                  const updated = [...prev];
                  const last = updated[updated.length - 1];
                  if (last && last.role === 'assistant') last.intent = parsed.intent;
                  return updated;
                });
                continue;
              }
              if (parsed.text) {            // message 事件 → 累加答案文本，并清掉状态提示
                accumulatedReply += parsed.text;
                setStatus('');
              }
            } catch {
              accumulatedReply += line.slice(6);  // JSON 解析失败就原样当文本追加
            }

            // 把累计文本写回「最后一条 assistant 消息」的 content，实现逐字渲染
            setMessages(prev => {
              const updated = [...prev];
              const lastIdx = updated.length - 1;
              if (lastIdx >= 0 && updated[lastIdx].role === 'assistant') {
                updated[lastIdx] = {
                  ...updated[lastIdx],
                  content: accumulatedReply
                };
              }
              return updated;
            });
          }
        }
      }
      fetchSessions(); // 对话完成后更新会话标题和时序
    } catch (err) {
      setMessages(prev => [
        ...prev,
        { role: 'assistant', content: `❌ 请求失败: ${err instanceof Error ? err.message : '服务无响应'}` }
      ]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex h-screen w-full bg-[#131314] text-[#e3e3e3] overflow-hidden">

      {/* 1. 左侧历史记录侧边栏 (Gemini Drawer) */}
      <aside
        className={`${
          isSidebarOpen ? 'w-64 border-r border-[#444746]/40' : 'w-0 border-none'
        } bg-[#1e1f20] flex flex-col transition-all duration-300 ease-in-out overflow-hidden shrink-0 z-20`}
      >
        {/* 新建会话按钮区 */}
        <div className="p-3">
          <button
            onClick={createNewSession}
            className="w-full flex items-center justify-between py-2.5 px-3.5 bg-[#282a2c] hover:bg-[#333537] text-xs font-medium text-[#e3e3e3] rounded-2xl border border-[#444746]/30 transition-all shadow-sm group"
          >
            <span className="flex items-center gap-2">
              <Plus className="w-4 h-4 text-[#a8c7fa] group-hover:scale-110 transition-transform" />
              新建对话
            </span>
            <span className="text-[10px] text-[#8e918f] bg-[#1e1f20] px-1.5 py-0.5 rounded">New</span>
          </button>
        </div>

        <div className="px-3 pb-1.5 text-[11px] font-medium text-[#8e918f]">历史记录</div>

        {/* 历史会话列表：点击切换，悬停显示删除按钮 */}
        <div className="flex-1 overflow-y-auto px-2 space-y-1">
          {sessions.map(s => (
            <div
              key={s._id}
              onClick={() => switchSession(s._id)}
              className={`group flex items-center justify-between px-3 py-2.5 rounded-xl cursor-pointer text-xs transition-all ${
                currentSessionId === s._id
                  ? 'bg-[#282a2c] text-[#a8c7fa] font-medium border border-[#444746]/50 shadow-sm'
                  : 'text-[#c4c7c5] hover:bg-[#282a2c]/60'
              }`}
            >
              <div className="flex items-center gap-2 truncate flex-1 mr-1">
                <MessageSquare className={`w-3.5 h-3.5 shrink-0 ${currentSessionId === s._id ? 'text-[#a8c7fa]' : 'text-[#8e918f]'}`} />
                <span className="truncate">{s.title || "未命名会话"}</span>
              </div>
              <button
                onClick={(e) => deleteSession(e, s._id)}
                title="删除会话"
                className="opacity-0 group-hover:opacity-100 p-1 text-[#8e918f] hover:text-rose-400 hover:bg-[#1e1f20] rounded-md transition-all shrink-0"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            </div>
          ))}
        </div>
      </aside>

      {/* 2. 右侧主交互区 */}
      <div className="flex-1 flex flex-col min-w-0 h-full">

        {/* 顶部轻量标头：收起侧栏按钮 + 产品名 + 刷新目录树 */}
        <header className="px-4 py-3 flex items-center justify-between border-b border-[#282a2c]/60 bg-[#131314]/80 backdrop-blur-md z-10">
          <div className="flex items-center gap-2">
            <button
              onClick={() => setIsSidebarOpen(!isSidebarOpen)}
              title={isSidebarOpen ? "收起侧边栏" : "展开侧边栏"}
              className="p-1.5 rounded-lg hover:bg-[#282a2c] text-[#c4c7c5] hover:text-[#f0f4f9] transition-colors"
            >
              <PanelLeft className="w-4 h-4" />
            </button>
            <div className="w-6 h-6 rounded-full bg-gradient-to-tr from-[#1b2b48] to-[#2b1f48] border border-[#a8c7fa]/30 flex items-center justify-center">
              <Sparkles className="w-3.5 h-3.5 text-[#a8c7fa]" />
            </div>
            <span className="font-medium text-sm tracking-wide text-[#e3e3e3]">CogniDuo</span>
          </div>
          <button
            onClick={fetchVaultTree}
            title="重新同步 Vault 目录树"
            className="p-1.5 rounded-full hover:bg-[#282a2c] text-[#c4c7c5] transition-colors"
          >
            <RefreshCw className="w-4 h-4" />
          </button>
        </header>

        {/* 消息滚动流 */}
        <main className="flex-1 overflow-y-auto px-4 md:px-8 py-6 space-y-6">
          {/* 空状态：没有消息时显示欢迎提示 */}
          {messages.length === 0 && (
            <div className="h-full flex flex-col items-center justify-center text-center select-none pb-12">
              <div className="w-12 h-12 rounded-2xl bg-[#1e1f20] border border-[#444746]/40 flex items-center justify-center mb-3 shadow-lg">
                <Sparkles className="w-6 h-6 text-[#a8c7fa]" />
              </div>
              <h2 className="text-lg font-medium text-[#e3e3e3]">尽管发问吧！</h2>
              <p className="text-xs text-[#8e918f] max-w-sm mt-1">在下方选定笔记范围，进行深度答疑或自动查漏补缺与构建双链。</p>
            </div>
          )}

          {/* 逐条渲染消息 */}
          {messages.map((m, idx) => (
            <div key={idx} className="flex gap-3 max-w-4xl mx-auto">
              {/* 头像：assistant 用 Sparkles，user 用 User */}
              {m.role === 'assistant' ? (
                <div className="w-7 h-7 rounded-full bg-[#1e1f20] border border-[#444746]/40 flex items-center justify-center shrink-0 mt-1">
                  <Sparkles className="w-4 h-4 text-[#a8c7fa]" />
                </div>
              ) : (
                <div className="w-7 h-7 rounded-full bg-[#282a2c] flex items-center justify-center shrink-0 mt-1">
                  <User className="w-4 h-4 text-[#c4c7c5]" />
                </div>
              )}

              <div className="flex-1 min-w-0">
                {/* assistant 消息顶部的模式徽章 */}
                {m.role === 'assistant' && m.intent && (
                  <span className="inline-block text-[11px] font-medium tracking-wide text-[#a8c7fa] mb-1.5 px-2 py-0.5 rounded-md bg-[#1e1f20] border border-[#444746]/30">
                    {m.intent === 'organize' ? '🕸️笔记整理模式(DeepSeek v4)' : '🧠联网&学习模式(Qwen 3.8 Max)'}
                  </span>
                )}

                <div className="text-sm leading-relaxed text-[#e3e3e3]">
                  {/* 用户消息：纯文本气泡 */}
                  {m.role === 'user' ? (
                    <div className="inline-block bg-[#1e1f20] px-4 py-2.5 rounded-2xl border border-[#444746]/30 text-[#e3e3e3] whitespace-pre-wrap">
                      {m.content}
                    </div>
                  ) : (
                    /* assistant 消息：Markdown 渲染，定制各元素的暗色样式 */
                    <ReactMarkdown
                      remarkPlugins={[remarkGfm]}
                      components={{
                        strong: ({ children }) => (
                          <strong className="font-semibold text-[#f0f4f9]">{children}</strong>
                        ),
                        h1: ({ children }) => (
                          <h1 className="text-base font-semibold text-[#f0f4f9] mt-5 mb-2">{children}</h1>
                        ),
                        h2: ({ children }) => (
                          <h2 className="text-sm font-semibold text-[#f0f4f9] mt-4 mb-1.5">{children}</h2>
                        ),
                        h3: ({ children }) => (
                          <h3 className="text-xs font-semibold text-[#a8c7fa] mt-3 mb-1">{children}</h3>
                        ),
                        p: ({ children }) => (
                          <p className="mb-2.5 last:mb-0 leading-relaxed text-[#c4c7c5]">{formatObsidianLinks(children)}</p>
                        ),
                        ul: ({ children }) => (
                          <ul className="list-disc list-outside pl-4 mb-2.5 space-y-1 text-[#c4c7c5]">{children}</ul>
                        ),
                        ol: ({ children }) => (
                          <ol className="list-decimal list-outside pl-4 mb-2.5 space-y-1 text-[#c4c7c5]">{children}</ol>
                        ),
                        li: ({ children }) => (
                          <li className="leading-relaxed">{children}</li>
                        ),
                        // 代码块：带语言标签 + 复制按钮；行内代码走下面的简单样式
                        code: ({ className, children, ...props }) => {
                          const match = /language-(\w+)/.exec(className || '');
                          const codeString = String(children).replace(/\n$/, '');
                          const isBlock = match || codeString.includes('\n');
                          const blockKey = `code-${idx}-${codeString.slice(0, 8)}`;

                          if (isBlock) {
                            return (
                              <div className="my-4 rounded-xl bg-[#1e1f20] border border-[#444746]/40 overflow-hidden shadow-md">
                                <div className="flex items-center justify-between px-4 py-2 bg-[#282a2c]/80 border-b border-[#444746]/30 text-xs">
                                  <span className="font-medium text-[#e3e3e3]">{match ? match[1] : 'Code'}</span>
                                  <button
                                    onClick={() => handleCopyCode(codeString, blockKey)}
                                    className="flex items-center gap-1 text-[#c4c7c5] hover:text-[#f0f4f9] transition-colors p-1 rounded hover:bg-[#333537]"
                                  >
                                    {copiedCodeIdx === blockKey ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                                    <span className="text-[11px]">{copiedCodeIdx === blockKey ? '已复制' : '复制'}</span>
                                  </button>
                                </div>
                                <pre className="p-4 text-xs font-mono overflow-x-auto text-[#e3e3e3] leading-relaxed">
                                  <code>{children}</code>
                                </pre>
                              </div>
                            );
                          }
                          return (
                            <code className="bg-[#1e1f20] text-[#a8c7fa] px-1.5 py-0.5 rounded text-xs font-mono border border-[#444746]/40">
                              {children}
                            </code>
                          );
                        },
                        table: ({ children }) => (
                          <div className="overflow-x-auto my-3 border border-[#444746]/40 rounded-xl">
                            <table className="min-w-full text-xs text-left border-collapse">{children}</table>
                          </div>
                        ),
                        thead: ({ children }) => (
                          <thead className="bg-[#1e1f20] text-[#e3e3e3] font-medium border-b border-[#444746]/40">{children}</thead>
                        ),
                        tbody: ({ children }) => (
                          <tbody className="divide-y divide-[#444746]/30 bg-[#131314]">{children}</tbody>
                        ),
                        th: ({ children }) => (
                          <th className="px-3.5 py-2.5 border-r border-[#444746]/30 last:border-r-0">{children}</th>
                        ),
                        td: ({ children }) => (
                          <td className="px-3.5 py-2 border-r border-[#444746]/30 last:border-r-0 text-[#c4c7c5]">{formatObsidianLinks(children)}</td>
                        ),
                        blockquote: ({ children }) => (
                          <blockquote className="border-l-2 border-[#a8c7fa] pl-3 my-2 text-[#8e918f] italic bg-[#1e1f20]/40 py-1 rounded-r">
                            {children}
                          </blockquote>
                        )
                      }}
                    >
                      {preprocessMarkdown(m.content)}
                    </ReactMarkdown>
                  )}
                  {/* assistant 消息渲染完后，追加「复制整条回答」按钮 */}
                  {m.role === 'assistant' && m.content && (
                    <div className="flex items-center gap-2 mt-2 pt-1 border-t border-[#444746]/20">
                      <button
                        onClick={() => handleCopyMessage(m.content, idx)}
                        className="flex items-center gap-1.5 px-2 py-1 rounded-lg text-xs text-[#8e918f] hover:text-[#e3e3e3] hover:bg-[#1e1f20] transition-colors"
                        title="复制整条回答"
                      >
                        {copiedMsgIdx === idx ? (
                          <>
                            <Check className="w-3.5 h-3.5 text-emerald-400" />
                            <span className="text-[11px] text-emerald-400 font-medium">已复制完整内容</span>
                          </>
                        ) : (
                          <>
                            <Copy className="w-3.5 h-3.5" />
                            <span className="text-[11px]">复制回答</span>
                          </>
                        )}
                      </button>
                    </div>
                  )}
                </div>
              </div>
            </div>
          ))}
          {/* 滚动锚点：新消息时滚到这里 */}
          <div ref={messagesEndRef} />
        </main>

        {/* 底部输入控制区域 */}
        <footer className="p-4 bg-gradient-to-t from-[#131314] via-[#131314] to-transparent">
          <div className="max-w-4xl mx-auto flex flex-col">

            {/* 输入框上方的小卡片组：检索范围选择 + 模式切换 */}
            <div className="flex flex-wrap items-center gap-2 mb-2 px-1 text-xs">
              {/* 检索范围：全局 / 文件夹 / 单文件 */}
              <div className="flex items-center gap-1.5 bg-[#1e1f20] hover:bg-[#282a2c] border border-[#444746]/40 rounded-xl px-2.5 py-1.5 transition-all text-[#c4c7c5]">
                <Layers className="w-3.5 h-3.5 text-[#a8c7fa]" />
                <select
                  value={scopeType}
                  onChange={(e) => setScopeType(e.target.value as any)}
                  className="bg-transparent border-none text-[#e3e3e3] focus:outline-none cursor-pointer pr-1"
                >
                  <option value="all" className="bg-[#1e1f20] text-[#e3e3e3]">🌐 全局知识库</option>
                  <option value="folder" className="bg-[#1e1f20] text-[#e3e3e3]">📁 目标文件夹</option>
                  <option value="file" className="bg-[#1e1f20] text-[#e3e3e3]">📄 目标笔记</option>
                </select>

                {scopeType === 'folder' && (
                  <select
                    value={selectedFolder}
                    onChange={(e) => setSelectedFolder(e.target.value)}
                    className="bg-transparent border-l border-[#444746]/60 pl-2 text-[#a8c7fa] focus:outline-none cursor-pointer max-w-[140px] truncate"
                  >
                    <option value="" className="bg-[#1e1f20] text-[#e3e3e3]">选择文件夹</option>
                    {vaultTree.folders.map(f => <option key={f} value={f} className="bg-[#1e1f20] text-[#e3e3e3]">{f}</option>)}
                  </select>
                )}

                {scopeType === 'file' && (
                  <select
                    value={selectedFile}
                    onChange={(e) => setSelectedFile(e.target.value)}
                    className="bg-transparent border-l border-[#444746]/60 pl-2 text-[#a8c7fa] focus:outline-none cursor-pointer max-w-[140px] truncate"
                  >
                    <option value="" className="bg-[#1e1f20] text-[#e3e3e3]">选择文件</option>
                    {vaultTree.files.map(f => <option key={f} value={f} className="bg-[#1e1f20] text-[#e3e3e3]">{f}</option>)}
                  </select>
                )}
              </div>

              {/* 模式切换：自动路由 / 学习 / 整理 */}
              <div className="flex items-center gap-1 bg-[#1e1f20] border border-[#444746]/40 rounded-xl p-0.5 text-[#c4c7c5]">
                <button
                  onClick={() => setModeOverride('auto')}
                  className={`px-2.5 py-1 rounded-lg transition-all ${modeOverride === 'auto' ? 'bg-[#282a2c] text-[#f0f4f9] font-medium shadow-sm' : 'hover:text-[#e3e3e3]'}`}
                >
                  自动路由
                </button>
                <button
                  onClick={() => setModeOverride('learning')}
                  className={`px-2.5 py-1 rounded-lg flex items-center gap-1 transition-all ${modeOverride === 'learning' ? 'bg-[#282a2c] text-[#a8c7fa] font-medium shadow-sm' : 'hover:text-[#e3e3e3]'}`}
                >
                  <Brain className="w-3 h-3" /> 学习
                </button>
                <button
                  onClick={() => setModeOverride('organize')}
                  className={`px-2.5 py-1 rounded-lg flex items-center gap-1 transition-all ${modeOverride === 'organize' ? 'bg-[#282a2c] text-emerald-400 font-medium shadow-sm' : 'hover:text-[#e3e3e3]'}`}
                >
                  <Network className="w-3 h-3" /> 整理
                </button>
              </div>
            </div>

            {/* 进行中状态提示（检索/思考/搜索） */}
            {loading && status && (
              <div className="flex items-center gap-2 mb-2 px-1 text-xs text-[#8e918f]">
                <RefreshCw className="w-3 h-3 animate-spin text-[#a8c7fa]" />
                <span>{status}</span>
              </div>
            )}

            {/* Gemini 胶囊输入框 */}
            <div className="relative flex items-end bg-[#1e1f20] hover:bg-[#282a2c]/60 focus-within:bg-[#1e1f20] rounded-[26px] border border-[#444746]/40 focus-within:border-[#a8c7fa]/60 transition-all px-3 py-2 shadow-lg">
              <button
                type="button"
                className="p-2 text-[#c4c7c5] hover:text-[#f0f4f9] hover:bg-[#282a2c] rounded-full transition-colors mb-0.5 shrink-0"
                title="新建对话"
                onClick={createNewSession}
              >
                <span className="text-lg leading-none font-light">+</span>
              </button>

              <textarea
                ref={textareaRef}
                rows={1}
                value={input}
                disabled={loading}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  // Enter 发送，Shift+Enter 换行
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    handleSend();
                  }
                }}
                placeholder={loading ? "思考中..." : "問問 CogniDuo 或提出 Obsidian 整理要求..."}
                className="flex-1 bg-transparent text-sm text-[#e3e3e3] placeholder-[#8e918f] focus:outline-none resize-none px-2 py-2 leading-relaxed overflow-y-auto max-h-[180px] disabled:opacity-50"
              />

              <button
                onClick={handleSend}
                disabled={loading || !input.trim()}
                className="p-2 mb-0.5 rounded-full bg-[#282a2c] text-[#e3e3e3] hover:bg-[#333537] hover:text-[#a8c7fa] disabled:opacity-30 disabled:hover:bg-[#282a2c] disabled:hover:text-[#e3e3e3] transition-all shrink-0"
              >
                <Send className="w-4 h-4" />
              </button>
            </div>

            {/* 免责提示 */}
            <div className="text-center text-[10px] text-[#8e918f] mt-1.5">
              CogniDuo · 检索内容仅供参考，请核对重要笔记信息
            </div>
          </div>
        </footer>
      </div>
    </div>
  );
}
