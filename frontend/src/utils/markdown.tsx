/**
 * Markdown 预处理与 Obsidian 双链徽章渲染工具（frontend/src/utils/markdown.tsx）。
 */
import React from 'react';
import { FileText } from 'lucide-react';

/**
 * 预处理大模型流式输出的 Markdown：
 * 修正行尾多余空格、字面量 `\n`、表格/标题前缺少空行等常见问题，保证 ReactMarkdown 渲染整齐。
 */
export function preprocessMarkdown(raw: string): string {
  if (!raw) return '';
  let text = raw.replace(/[ \t]+$/gm, '');
  if (text.includes('\\n') && !text.includes('\n')) {
    text = text.replace(/\\n/g, '\n');
  }
  text = text.replace(/([^\n|])\n(\s*\|)/g, '$1\n\n$2');
  text = text.replace(/([^\n])\n(#{1,6} )/g, '$1\n\n$2');
  return text;
}

/**
 * 递归把文本节点中的 Obsidian 双链 `[[笔记名]]` 替换为胶囊徽章组件。
 */
export function formatObsidianLinks(node: React.ReactNode): React.ReactNode {
  if (typeof node === 'string') {
    const parts = node.split(/(\[\[.*?\]\])/g);
    return parts.map((part, index) => {
      if (part.startsWith('[[') && part.endsWith(']]')) {
        const title = part.slice(2, -2);
        return (
          <span
            key={index}
            className="inline-flex items-center gap-1 px-2 py-0.5 my-0.5 rounded-full text-xs font-medium bg-[var(--surface-2)] text-[var(--accent-blue)] border border-[var(--border)]/40 hover:bg-[var(--surface-3)] transition-colors cursor-pointer"
          >
            <FileText className="w-3 h-3 text-[var(--accent-blue)]" />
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
}
