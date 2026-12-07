/**
 * Gemini 客户端风格一体化大输入框（frontend/src/components/ChatInput.tsx）。
 *
 * 设计亮点：
 * - 将原本零散在外部的「检索范围」和「模式切换」优雅融合进圆角大容器的底部工具栏；
 * - 上半区宽敞输入（自动增高），下半区单行药丸控件 + 渐变高亮发送按钮，半屏宽度下依然清爽不拥挤。
 */
import React, { useEffect, useRef } from 'react';
import { ArrowUp, Brain, Layers, Network, Sparkles } from 'lucide-react';
import type { ModeOverride, ScopeType, VaultTree } from '../types/chat';

interface ChatInputProps {
  input: string;
  loading: boolean;
  vaultTree: VaultTree;
  scopeType: ScopeType;
  selectedFolder: string;
  selectedFile: string;
  modeOverride: ModeOverride;
  onInputChange: (val: string) => void;
  onScopeTypeChange: (val: ScopeType) => void;
  onSelectedFolderChange: (val: string) => void;
  onSelectedFileChange: (val: string) => void;
  onModeOverrideChange: (val: ModeOverride) => void;
  onSend: () => void;
}

export const ChatInput: React.FC<ChatInputProps> = ({
  input,
  loading,
  vaultTree,
  scopeType,
  selectedFolder,
  selectedFile,
  modeOverride,
  onInputChange,
  onScopeTypeChange,
  onSelectedFolderChange,
  onSelectedFileChange,
  onModeOverrideChange,
  onSend,
}) => {
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
      const scrollHeight = textareaRef.current.scrollHeight;
      textareaRef.current.style.height = `${Math.min(scrollHeight, 180)}px`;
    }
  }, [input]);

  const canSend = !loading && Boolean(input.trim());

  return (
    <footer className="shrink-0 px-3 md:px-6 pb-4 pt-2">
      <div className="max-w-3xl mx-auto">
        {/* Gemini 风格一体化双层大胶囊容器 */}
        <div className="input-glow bg-[var(--surface)] rounded-[28px] border border-[var(--border)]/55 shadow-xl px-4 pt-3 pb-2.5">
          {/* 上半区：文本输入 */}
          <textarea
            ref={textareaRef}
            rows={1}
            value={input}
            disabled={loading}
            onChange={(e) => onInputChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                onSend();
              }
            }}
            placeholder={loading ? 'CogniDuo 正在思考中...' : '问问 CogniDuo，或让它帮你梳理笔记与双链...'}
            className="w-full bg-transparent text-[14.5px] text-[var(--text-bright)] placeholder-[var(--text-dim)] focus:outline-none resize-none leading-relaxed overflow-y-auto max-h-[180px] disabled:opacity-50"
          />

          {/* 下半区：内置工具栏（左侧范围 & 模式，右侧发送按钮） */}
          <div className="flex flex-wrap items-center justify-between gap-2 mt-2.5 pt-2 border-t border-[var(--border)]/25">
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              {/* 检索范围药丸 */}
              <div className="flex items-center gap-1 bg-[var(--surface-2)] hover:bg-[var(--surface-3)]/80 border border-[var(--border)]/35 rounded-full px-2.5 py-1 transition-colors text-[var(--text-muted)]">
                <Layers className="w-3.5 h-3.5 text-[var(--accent-blue)] shrink-0" />
                <select
                  value={scopeType}
                  onChange={(e) => onScopeTypeChange(e.target.value as ScopeType)}
                  className="bg-transparent border-none text-[var(--text)] text-xs focus:outline-none cursor-pointer"
                >
                  <option value="all" className="bg-[var(--surface)] text-[var(--text)]">
                    全局知识库
                  </option>
                  <option value="folder" className="bg-[var(--surface)] text-[var(--text)]">
                    目标文件夹
                  </option>
                  <option value="file" className="bg-[var(--surface)] text-[var(--text)]">
                    目标笔记
                  </option>
                  <option value="none" className="bg-[var(--surface)] text-[var(--text)]">
                    不检索直答
                  </option>
                </select>

                {scopeType === 'folder' && (
                  <select
                    value={selectedFolder}
                    onChange={(e) => onSelectedFolderChange(e.target.value)}
                    className="bg-transparent border-l border-[var(--border)]/60 pl-1.5 ml-0.5 text-[var(--accent-blue)] text-xs focus:outline-none cursor-pointer max-w-[130px] truncate"
                  >
                    <option value="" className="bg-[var(--surface)] text-[var(--text)]">
                      选文件夹
                    </option>
                    {vaultTree.folders.map((f) => (
                      <option key={f} value={f} className="bg-[var(--surface)] text-[var(--text)]">
                        {f}
                      </option>
                    ))}
                  </select>
                )}

                {scopeType === 'file' && (
                  <select
                    value={selectedFile}
                    onChange={(e) => onSelectedFileChange(e.target.value)}
                    className="bg-transparent border-l border-[var(--border)]/60 pl-1.5 ml-0.5 text-[var(--accent-purple)] text-xs focus:outline-none cursor-pointer max-w-[130px] truncate"
                  >
                    <option value="" className="bg-[var(--surface)] text-[var(--text)]">
                      选笔记
                    </option>
                    {vaultTree.files.map((f) => (
                      <option key={f} value={f} className="bg-[var(--surface)] text-[var(--text)]">
                        {f}
                      </option>
                    ))}
                  </select>
                )}
              </div>

              {/* 模式切换胶囊 */}
              <div className="flex items-center bg-[var(--surface-2)] border border-[var(--border)]/35 rounded-full p-0.5 text-[11px] text-[var(--text-muted)]">
                <button
                  type="button"
                  onClick={() => onModeOverrideChange('auto')}
                  className={`px-2.5 py-1 rounded-full flex items-center gap-1 transition-all ${
                    modeOverride === 'auto'
                      ? 'bg-[var(--surface)] text-[var(--text-bright)] font-medium shadow-sm'
                      : 'hover:text-[var(--text)]'
                  }`}
                >
                  <Sparkles className="w-3 h-3" />
                  自动
                </button>
                <button
                  type="button"
                  onClick={() => onModeOverrideChange('learning')}
                  className={`px-2.5 py-1 rounded-full flex items-center gap-1 transition-all ${
                    modeOverride === 'learning'
                      ? 'bg-[var(--surface)] text-[var(--accent-blue)] font-medium shadow-sm'
                      : 'hover:text-[var(--text)]'
                  }`}
                >
                  <Brain className="w-3 h-3" />
                  学习
                </button>
                <button
                  type="button"
                  onClick={() => onModeOverrideChange('organize')}
                  className={`px-2.5 py-1 rounded-full flex items-center gap-1 transition-all ${
                    modeOverride === 'organize'
                      ? 'bg-[var(--surface)] text-[var(--accent-purple)] font-medium shadow-sm'
                      : 'hover:text-[var(--text)]'
                  }`}
                >
                  <Network className="w-3 h-3" />
                  整理
                </button>
              </div>
            </div>

            {/* 发送按钮：输入有效时亮起 Gemini 渐变光 */}
            <button
              type="button"
              onClick={onSend}
              disabled={!canSend}
              title="发送 (Enter)"
              className={`w-8 h-8 rounded-full flex items-center justify-center transition-all shrink-0 ${
                canSend
                  ? 'gemini-orb text-white shadow-md hover:brightness-110 active:scale-95 cursor-pointer'
                  : 'bg-[var(--surface-2)] text-[var(--text-dim)] opacity-50 cursor-not-allowed'
              }`}
            >
              <ArrowUp className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="text-center text-[10px] text-[var(--text-dim)] mt-2 select-none">
          Enter 发送 · Shift + Enter 换行 · CogniDuo 检索结果仅供参考
        </div>
      </div>
    </footer>
  );
};
