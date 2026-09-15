import React, { useState, useEffect, useRef } from 'react';
import { 
  Send, Sparkles, FileText, Brain, Network, 
  Bot, User, RefreshCw 
} from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

const API_BASE = "http://127.0.0.1:8000";

interface Message {
  role: 'user' | 'assistant';
  content: string;
  intent?: string;
}

interface VaultTree {
  folders: string[];
  files: string[];
}

export default function App() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  
  const [vaultTree, setVaultTree] = useState<VaultTree>({ folders: [], files: [] });
  const [scopeType, setScopeType] = useState<'all' | 'folder' | 'file'>('all');
  const [selectedFolder, setSelectedFolder] = useState<string>('');
  const [selectedFile, setSelectedFile] = useState<string>('');
  const [modeOverride, setModeOverride] = useState<'auto' | 'learning' | 'organize'>('auto');
  
  const messagesEndRef = useRef<HTMLDivElement>(null);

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

  useEffect(() => {
    fetchVaultTree();
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, loading]);

  // 专为修复大模型表格输出设计的预处理器
  const preprocessMarkdown = (raw: string) => {
    if (!raw) return "";

    let text = raw;

    // 1. 去除每行行尾的多余空白字符，避免正则误伤
    text = text.replace(/[ \t]+$/gm, '');

    // 2. 兼容处理：若大模型直接输出了字面量转义的 "\n"，将其还原为真正换行
    if (text.includes('\\n') && !text.includes('\n')) {
      text = text.replace(/\\n/g, '\n');
    }

    // 3. 核心修复：只有当上一行【不是以 | 结尾】（即不是表格行），下一行【以 | 开头】时，才在表格上方补空行
    text = text.replace(/([^\n|])\n(\s*\|)/g, '$1\n\n$2');

    // 4. 保证标题行上方有空行
    text = text.replace(/([^\n])\n(#{1,6} )/g, '$1\n\n$2');

    return text;
  };

  // 递归处理 [[Wiki Link]]，避免干扰 React 的 strong 等子节点
  const formatObsidianLinks = (node: React.ReactNode): React.ReactNode => {
    if (typeof node === 'string') {
      const parts = node.split(/(\[\[.*?\]\])/g);
      return parts.map((part, index) => {
        if (part.startsWith('[[') && part.endsWith(']]')) {
          const title = part.slice(2, -2);
          return (
            <span 
              key={index} 
              className="inline-flex items-center gap-1 px-1.5 py-0.5 my-0.5 rounded text-xs font-semibold bg-purple-950/60 text-purple-300 border border-purple-500/40 hover:bg-purple-900/60 transition-colors cursor-pointer"
            >
              <FileText className="w-3 h-3 text-purple-400" />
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

  const handleSend = async () => {
    if (!input.trim() || loading) return;

    const userText = input;
    setInput('');
    
    let intentHint = "";
    if (modeOverride === 'learning') intentHint = "[学习提问] ";
    if (modeOverride === 'organize') intentHint = "[整理总结与双链推荐] ";

    const payload = {
      query: intentHint + userText,
      target_folder: scopeType === 'folder' ? selectedFolder : "",
      selected_files: scopeType === 'file' && selectedFile ? [selectedFile] : []
    };

    setMessages(prev => [
      ...prev, 
      { role: 'user', content: userText },
      { role: 'assistant', content: '', intent: modeOverride !== 'auto' ? modeOverride : undefined }
    ]);
    setLoading(true);

    try {
      const response = await fetch(`${API_BASE}/api/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });

      if (!response.body) throw new Error("No readable stream");

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let accumulatedReply = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || "";

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            const dataStr = line.slice(6).trim();
            if (!dataStr) continue;

            try {
              const parsed = JSON.parse(dataStr);
              // 处理意图标签
              if (parsed.intent) {
                setMessages(prev => {
                  const updated = [...prev];
                  const last = updated[updated.length - 1];
                  if (last && last.role === 'assistant') last.intent = parsed.intent;
                  return updated;
                });
                continue;
              }
              // 处理正文 Token（包含完整换行符）
              if (parsed.text) {
                accumulatedReply += parsed.text;
              }
            } catch {
              // 兼容老格式或纯文本推送
              accumulatedReply += line.slice(6);
            }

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
    } catch (err) {
      setMessages(prev => [
        ...prev, 
        { role: 'assistant', content: `❌ 请求失败: ${err instanceof Error ? err.message : '网络异常'}` }
      ]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex flex-col h-screen w-full bg-[#18181b] text-zinc-200">
      {/* 顶部控制栏 */}
      <header className="border-b border-zinc-800 bg-[#202023] px-3 py-2 flex flex-col gap-2 shadow-sm">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="w-6 h-6 rounded bg-purple-600/30 border border-purple-500 flex items-center justify-center">
              <Brain className="w-3.5 h-3.5 text-purple-400" />
            </div>
            <span className="font-semibold text-sm tracking-wide text-zinc-100">Obsidian RAG</span>
          </div>

          <div className="flex items-center bg-zinc-900/90 rounded-md p-0.5 border border-zinc-700/60 text-xs">
            <button
              onClick={() => setModeOverride('auto')}
              className={`px-2 py-1 rounded transition-colors ${modeOverride === 'auto' ? 'bg-zinc-700 text-white font-medium' : 'text-zinc-400 hover:text-zinc-200'}`}
            >
              自动
            </button>
            <button
              onClick={() => setModeOverride('learning')}
              className={`px-2 py-1 rounded flex items-center gap-1 transition-colors ${modeOverride === 'learning' ? 'bg-purple-600 text-white font-medium' : 'text-zinc-400 hover:text-zinc-200'}`}
            >
              <Brain className="w-3 h-3" /> 学习
            </button>
            <button
              onClick={() => setModeOverride('organize')}
              className={`px-2 py-1 rounded flex items-center gap-1 transition-colors ${modeOverride === 'organize' ? 'bg-emerald-600 text-white font-medium' : 'text-zinc-400 hover:text-zinc-200'}`}
            >
              <Network className="w-3 h-3" /> 整理
            </button>
          </div>
        </div>

        <div className="flex items-center gap-2 text-xs">
          <select
            value={scopeType}
            onChange={(e) => setScopeType(e.target.value as any)}
            className="bg-zinc-900 border border-zinc-700 rounded px-2 py-1 text-zinc-300 focus:outline-none focus:border-purple-500"
          >
            <option value="all">🌐 全局库</option>
            <option value="folder">📁 指定文件夹</option>
            <option value="file">📄 指定文件</option>
          </select>

          {scopeType === 'folder' && (
            <select
              value={selectedFolder}
              onChange={(e) => setSelectedFolder(e.target.value)}
              className="flex-1 bg-zinc-900 border border-zinc-700 rounded px-2 py-1 text-zinc-300 truncate focus:outline-none focus:border-purple-500"
            >
              <option value="">-- 选择目标文件夹 --</option>
              {vaultTree.folders.map(f => <option key={f} value={f}>{f}</option>)}
            </select>
          )}

          {scopeType === 'file' && (
            <select
              value={selectedFile}
              onChange={(e) => setSelectedFile(e.target.value)}
              className="flex-1 bg-zinc-900 border border-zinc-700 rounded px-2 py-1 text-zinc-300 truncate focus:outline-none focus:border-purple-500"
            >
              <option value="">-- 选择目标笔记 --</option>
              {vaultTree.files.map(f => <option key={f} value={f}>{f}</option>)}
            </select>
          )}

          <button 
            onClick={fetchVaultTree}
            title="刷新目录树"
            className="p-1 text-zinc-400 hover:text-zinc-200 rounded border border-zinc-700 bg-zinc-900"
          >
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
        </div>
      </header>

      {/* 对话消息展示区 */}
      <main className="flex-1 overflow-y-auto px-4 py-3 space-y-4">
        {messages.length === 0 && (
          <div className="h-full flex flex-col items-center justify-center text-zinc-500 text-xs text-center px-6">
            <Sparkles className="w-8 h-8 mb-2 text-purple-500/40" />
            <p className="font-medium text-zinc-400">右屏 Agent 就绪</p>
            <p className="mt-1">左侧编辑 Obsidian 笔记，右侧直接提问，或选择目标文件夹生成知识图谱与双链建议。</p>
          </div>
        )}

        {messages.map((m, idx) => (
          <div key={idx} className={`flex gap-2.5 ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
            {m.role === 'assistant' && (
              <div className="w-6 h-6 rounded-full bg-purple-600/30 border border-purple-500/50 flex items-center justify-center shrink-0 mt-0.5">
                <Bot className="w-3.5 h-3.5 text-purple-400" />
              </div>
            )}
            
            <div className={`flex flex-col max-w-[88%] ${m.role === 'user' ? 'items-end' : 'items-start'}`}>
              {m.intent && m.role === 'assistant' && (
                <span className="text-[10px] uppercase font-semibold tracking-wider text-purple-400 mb-1 px-1.5 py-0.2 rounded bg-purple-950/40 border border-purple-900/60">
                  {m.intent === 'organize' ? '🕸️ 整理模式' : '🧠 学习模式'}
                </span>
              )}

              <div className={`px-3.5 py-2.5 rounded-lg text-sm leading-relaxed shadow-sm ${
                m.role === 'user'
                  ? 'bg-purple-600 text-white rounded-tr-none'
                  : 'bg-[#252528] border border-zinc-800/90 text-zinc-200 rounded-tl-none w-full'
              }`}>
                {m.role === 'user' ? (
                  m.content
                ) : (
                  <ReactMarkdown 
                    remarkPlugins={[remarkGfm]}
                    components={{
                      // 粗体：紫色加亮粗体
                      strong: ({ children }) => (
                        <strong className="font-bold text-purple-300 mx-0.5">{children}</strong>
                      ),
                      // 标题样式
                      h1: ({ children }) => (
                        <h1 className="text-base font-bold text-zinc-100 mt-4 mb-2 pb-1 border-b border-zinc-700">{children}</h1>
                      ),
                      h2: ({ children }) => (
                        <h2 className="text-sm font-semibold text-zinc-100 mt-3 mb-1.5">{children}</h2>
                      ),
                      h3: ({ children }) => (
                        <h3 className="text-xs font-semibold text-purple-400 mt-2.5 mb-1">{children}</h3>
                      ),
                      // 段落
                      p: ({ children }) => (
                        <p className="mb-2 last:mb-0 leading-relaxed text-zinc-300">{formatObsidianLinks(children)}</p>
                      ),
                      // 列表样式
                      ul: ({ children }) => (
                        <ul className="list-disc list-outside pl-4 mb-2 space-y-1 text-zinc-300">{children}</ul>
                      ),
                      ol: ({ children }) => (
                        <ol className="list-decimal list-outside pl-4 mb-2 space-y-1 text-zinc-300">{children}</ol>
                      ),
                      li: ({ children }) => (
                        <li className="leading-relaxed">{children}</li>
                      ),
                      // 表格组件配置
                      table: ({ children }) => (
                        <div className="overflow-x-auto my-3 border border-zinc-700 rounded-lg shadow-sm">
                          <table className="min-w-full text-xs text-left border-collapse">{children}</table>
                        </div>
                      ),
                      thead: ({ children }) => (
                        <thead className="bg-zinc-800 text-zinc-200 font-semibold border-b border-zinc-700">{children}</thead>
                      ),
                      tbody: ({ children }) => (
                        <tbody className="divide-y divide-zinc-800 bg-zinc-900/40">{children}</tbody>
                      ),
                      th: ({ children }) => (
                        <th className="px-3 py-2 border-r border-zinc-700 last:border-r-0 font-medium">{children}</th>
                      ),
                      td: ({ children }) => (
                        <td className="px-3 py-2 border-r border-zinc-800 last:border-r-0 text-zinc-300">{children}</td>
                      ),
                      // 引用
                      blockquote: ({ children }) => (
                        <blockquote className="border-l-2 border-purple-500 pl-3 my-2 text-zinc-400 italic bg-purple-950/20 py-1 rounded-r">
                          {children}
                        </blockquote>
                      ),
                      // 行内代码
                      code: ({ children }) => (
                        <code className="bg-zinc-900 text-purple-300 px-1.5 py-0.5 rounded text-xs font-mono border border-zinc-700/50">
                          {children}
                        </code>
                      )
                    }}
                  >
                    {preprocessMarkdown(m.content)}
                  </ReactMarkdown>
                )}
              </div>
            </div>

            {m.role === 'user' && (
              <div className="w-6 h-6 rounded-full bg-zinc-700 flex items-center justify-center shrink-0 mt-0.5">
                <User className="w-3.5 h-3.5 text-zinc-300" />
              </div>
            )}
          </div>
        ))}
        <div ref={messagesEndRef} />
      </main>

      {/* 底部输入框 */}
      <footer className="p-3 border-t border-zinc-800 bg-[#1e1e21]">
        <div className="flex items-center bg-zinc-900 border border-zinc-700/80 rounded-lg px-3 py-1.5 focus-within:border-purple-500 transition-colors">
          <input
            type="text"
            value={input}
            disabled={loading}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && !e.shiftKey && handleSend()}
            placeholder={loading ? "思考中..." : "向知识库提问，或要求整理结构 (Enter 发送)..."}
            className="flex-1 bg-transparent text-sm text-zinc-100 placeholder-zinc-500 focus:outline-none disabled:opacity-50"
          />
          <button
            onClick={handleSend}
            disabled={loading || !input.trim()}
            className="p-1.5 ml-2 bg-purple-600 hover:bg-purple-500 disabled:opacity-40 disabled:hover:bg-purple-600 rounded text-white transition-colors"
          >
            <Send className="w-3.5 h-3.5" />
          </button>
        </div>
      </footer>
    </div>
  );
}