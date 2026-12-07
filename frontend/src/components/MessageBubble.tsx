/**
 * Gemini 风格单条消息渲染组件（frontend/src/components/MessageBubble.tsx）。
 *
 * 视觉层级：
 * - 用户消息：右对齐柔和圆角气泡（与 Gemini 客户端一致），一眼区分问与答；
 * - AI 回答：左对齐宽敞通透排版 + 渐变星芒图标 + 模式徽章 + 细腻的三点呼吸思考状态。
 */
import React, { useState } from 'react';
import { Check, Copy, Sparkles } from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import type { Message } from '../types/chat';
import { formatObsidianLinks, preprocessMarkdown } from '../utils/markdown';

interface MessageBubbleProps {
  message: Message;
  index: number;
  /** 当这是最新一条正在流式生成的助手消息且尚无内容时，展示呼吸思考动画 */
  isStreamingPlaceholder?: boolean;
  streamingStatus?: string;
}

export const MessageBubble: React.FC<MessageBubbleProps> = ({
  message,
  index,
  isStreamingPlaceholder = false,
  streamingStatus = '',
}) => {
  const [copiedCodeKey, setCopiedCodeKey] = useState<string | null>(null);
  const [copiedMessage, setCopiedMessage] = useState(false);

  const handleCopyCode = (codeText: string, key: string) => {
    navigator.clipboard.writeText(codeText);
    setCopiedCodeKey(key);
    setTimeout(() => setCopiedCodeKey(null), 2000);
  };

  const handleCopyFullMessage = () => {
    navigator.clipboard.writeText(message.content);
    setCopiedMessage(true);
    setTimeout(() => setCopiedMessage(false), 2000);
  };

  // ---- 用户消息：右对齐柔和胶囊气泡 ----
  if (message.role === 'user') {
    return (
      <div className="flex justify-end max-w-3xl mx-auto animate-msg-in">
        <div className="max-w-[85%] bg-[var(--user-bubble)] px-4 py-3 rounded-[22px] rounded-tr-md text-[14.5px] leading-relaxed text-[var(--text-bright)] whitespace-pre-wrap shadow-sm">
          {message.content}
        </div>
      </div>
    );
  }

  // ---- AI 助手消息：左对齐通透阅读区 ----
  return (
    <div className="flex items-start gap-3.5 max-w-3xl mx-auto animate-msg-in">
      <div
        className={`w-7 h-7 rounded-full gemini-orb flex items-center justify-center shrink-0 mt-0.5 shadow-sm ${
          isStreamingPlaceholder ? 'animate-pulse' : ''
        }`}
      >
        <Sparkles className="w-3.5 h-3.5 text-white" />
      </div>

      <div className="flex-1 min-w-0">
        {/* 模式徽章 */}
        {message.intent && (
          <div className="mb-1.5">
            <span
              className={`inline-flex items-center gap-1 text-[11px] font-medium px-2.5 py-0.5 rounded-full border ${
                message.intent === 'organize'
                  ? 'text-[var(--accent-purple)] bg-[var(--accent-purple)]/10 border-[var(--accent-purple)]/25'
                  : 'text-[var(--accent-blue)] bg-[var(--accent-blue)]/10 border-[var(--accent-blue)]/25'
              }`}
            >
              {message.intent === 'organize' ? '🕸️ 笔记整理模式' : '🧠 深度伴学模式'}
            </span>
          </div>
        )}

        {/* 等待首字时的 Gemini 呼吸思考态 */}
        {isStreamingPlaceholder && !message.content ? (
          <div className="inline-flex items-center gap-2.5 py-2 px-3.5 rounded-2xl bg-[var(--surface)]/75 border border-[var(--border)]/35 text-xs text-[var(--text-muted)]">
            <span className="flex items-center gap-1">
              <span className="w-1.5 h-1.5 rounded-full bg-[var(--accent-blue)] thinking-dot" />
              <span className="w-1.5 h-1.5 rounded-full bg-[var(--accent-purple)] thinking-dot" />
              <span className="w-1.5 h-1.5 rounded-full bg-[var(--accent-blue)] thinking-dot" />
            </span>
            <span>{streamingStatus || '正在思考与组织答案...'}</span>
          </div>
        ) : (
          <div className="text-[14.5px] leading-[1.75] text-[var(--text)]">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{
                strong: ({ children }) => (
                  <strong className="font-semibold text-[var(--text-bright)]">{children}</strong>
                ),
                h1: ({ children }) => (
                  <h1 className="text-lg font-semibold text-[var(--text-bright)] mt-5 mb-2.5">{children}</h1>
                ),
                h2: ({ children }) => (
                  <h2 className="text-[15.5px] font-semibold text-[var(--text-bright)] mt-4 mb-2">{children}</h2>
                ),
                h3: ({ children }) => (
                  <h3 className="text-sm font-semibold text-[var(--accent-blue)] mt-3.5 mb-1.5">{children}</h3>
                ),
                p: ({ children }) => (
                  <p className="mb-3 last:mb-0 text-[var(--text)]/95">{formatObsidianLinks(children)}</p>
                ),
                ul: ({ children }) => (
                  <ul className="list-disc list-outside pl-5 mb-3 space-y-1.5 text-[var(--text)]/90">
                    {children}
                  </ul>
                ),
                ol: ({ children }) => (
                  <ol className="list-decimal list-outside pl-5 mb-3 space-y-1.5 text-[var(--text)]/90">
                    {children}
                  </ol>
                ),
                li: ({ children }) => <li className="leading-relaxed">{children}</li>,
                code: ({ className, children }) => {
                  const match = /language-(\w+)/.exec(className || '');
                  const codeString = String(children).replace(/\n$/, '');
                  const isBlock = Boolean(match) || codeString.includes('\n');
                  const blockKey = `code-${index}-${codeString.slice(0, 8)}`;

                  if (isBlock) {
                    return (
                      <div className="my-4 rounded-2xl bg-[var(--surface)] border border-[var(--border)]/45 overflow-hidden shadow-sm">
                        <div className="flex items-center justify-between px-4 py-2 bg-[var(--surface-2)]/70 border-b border-[var(--border)]/35 text-xs">
                          <span className="font-medium text-[var(--text-muted)] lowercase">
                            {match ? match[1] : 'code'}
                          </span>
                          <button
                            onClick={() => handleCopyCode(codeString, blockKey)}
                            className="flex items-center gap-1.5 text-[var(--text-muted)] hover:text-[var(--text-bright)] transition-colors px-2 py-0.5 rounded-full hover:bg-[var(--surface-3)]"
                          >
                            {copiedCodeKey === blockKey ? (
                              <Check className="w-3.5 h-3.5 text-emerald-400" />
                            ) : (
                              <Copy className="w-3.5 h-3.5" />
                            )}
                            <span className="text-[11px]">
                              {copiedCodeKey === blockKey ? '已复制' : '复制代码'}
                            </span>
                          </button>
                        </div>
                        <pre className="p-4 text-[13px] font-mono overflow-x-auto text-[var(--text-bright)] leading-relaxed">
                          <code>{children}</code>
                        </pre>
                      </div>
                    );
                  }
                  return (
                    <code className="bg-[var(--surface-2)] text-[var(--accent-blue)] px-1.5 py-0.5 rounded-md text-[13px] font-mono">
                      {children}
                    </code>
                  );
                },
                table: ({ children }) => (
                  <div className="overflow-x-auto my-3.5 border border-[var(--border)]/45 rounded-2xl">
                    <table className="min-w-full text-xs text-left border-collapse">{children}</table>
                  </div>
                ),
                thead: ({ children }) => (
                  <thead className="bg-[var(--surface-2)]/80 text-[var(--text-bright)] font-medium border-b border-[var(--border)]/45">
                    {children}
                  </thead>
                ),
                tbody: ({ children }) => (
                  <tbody className="divide-y divide-[var(--border)]/30 bg-[var(--surface)]/40">
                    {children}
                  </tbody>
                ),
                th: ({ children }) => (
                  <th className="px-3.5 py-2.5 border-r border-[var(--border)]/30 last:border-r-0">
                    {children}
                  </th>
                ),
                td: ({ children }) => (
                  <td className="px-3.5 py-2 border-r border-[var(--border)]/30 last:border-r-0 text-[var(--text-muted)]">
                    {formatObsidianLinks(children)}
                  </td>
                ),
                blockquote: ({ children }) => (
                  <blockquote className="border-l-2 border-[var(--accent-blue)] pl-3.5 my-3 text-[var(--text-muted)] bg-[var(--surface)]/55 py-1.5 rounded-r-xl">
                    {children}
                  </blockquote>
                ),
              }}
            >
              {preprocessMarkdown(message.content)}
            </ReactMarkdown>

            {/* 底部轻操作栏 */}
            {message.content && (
              <div className="flex items-center gap-2 mt-2.5">
                <button
                  onClick={handleCopyFullMessage}
                  className="flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs text-[var(--text-dim)] hover:text-[var(--text)] hover:bg-[var(--surface-2)] transition-colors"
                  title="复制整条回答"
                >
                  {copiedMessage ? (
                    <>
                      <Check className="w-3.5 h-3.5 text-emerald-400" />
                      <span className="text-[11px] text-emerald-400 font-medium">已复制</span>
                    </>
                  ) : (
                    <>
                      <Copy className="w-3.5 h-3.5" />
                      <span className="text-[11px]">复制</span>
                    </>
                  )}
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
