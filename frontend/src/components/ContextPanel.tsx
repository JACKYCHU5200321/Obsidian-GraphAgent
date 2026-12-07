/**
 * 右侧悬浮上下文卡片（frontend/src/components/ContextPanel.tsx）。
 *
 * 职责：
 * 1. 实时展示 Agent 当前运行状态；
 * 2. 展示本次本地检索命中的笔记来源；
 * 3. 展示知识库同步健康概览（若有 error/partial 文件直接列出，方便随时排查）。
 */
import React from 'react';
import { AlertTriangle, CheckCircle2, FileText, RefreshCw, X } from 'lucide-react';
import type { VaultSyncStatus } from '../types/chat';

interface ContextPanelProps {
  open: boolean;
  loading: boolean;
  status: string;
  sources: string[];
  vaultStatus: VaultSyncStatus | null;
  onClose: () => void;
}

export const ContextPanel: React.FC<ContextPanelProps> = ({
  open,
  loading,
  status,
  sources,
  vaultStatus,
  onClose,
}) => {
  const syncedCount = vaultStatus?.counts_by_status?.synced ?? 0;
  const problemFiles = vaultStatus?.problem_files ?? [];

  return (
    <aside
      className={`fixed right-3 top-16 w-72 max-h-[calc(100vh-5rem)] glass-panel rounded-[22px] z-40 flex flex-col overflow-hidden transition-all duration-300 ease-out ${
        open ? 'translate-x-0 opacity-100' : 'translate-x-[120%] opacity-0 pointer-events-none'
      }`}
    >
      <div className="flex items-center justify-between px-4 py-3 border-b border-[var(--border)]/40">
        <span className="text-xs font-semibold text-[var(--text-muted)]">上下文与状态</span>
        <button
          onClick={onClose}
          title="收起面板"
          className="p-1 rounded-full hover:bg-[var(--surface-2)] text-[var(--text-dim)] hover:text-[var(--text)] transition-colors"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      </div>

      <div className="overflow-y-auto p-4 space-y-4">
        {/* 1. 运行状态 */}
        <div>
          <div className="text-[11px] font-medium text-[var(--text-dim)] mb-1.5">运行状态</div>
          <div className="flex items-center gap-2 text-xs text-[var(--text-muted)] bg-[var(--surface)]/70 px-3 py-2 rounded-xl border border-[var(--border)]/30">
            {loading ? (
              <>
                <RefreshCw className="w-3.5 h-3.5 animate-spin text-[var(--accent-blue)] shrink-0" />
                <span className="truncate">{status || '正在推理...'}</span>
              </>
            ) : (
              <>
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                <span>就绪，等待提问</span>
              </>
            )}
          </div>
        </div>

        {/* 2. 本次检索命中的笔记 */}
        <div>
          <div className="text-[11px] font-medium text-[var(--text-dim)] mb-1.5">
            本次命中笔记 {sources.length > 0 && `(${sources.length})`}
          </div>
          {sources.length === 0 ? (
            <p className="text-xs text-[var(--text-dim)] leading-relaxed">
              暂无引用（未触发本地检索或尚未提问）
            </p>
          ) : (
            <ul className="space-y-1.5">
              {sources.map((s, i) => (
                <li
                  key={i}
                  className="flex items-start gap-2 text-xs text-[var(--text-muted)] bg-[var(--surface)]/60 px-2.5 py-1.5 rounded-xl border border-[var(--border)]/30 leading-snug"
                >
                  <FileText className="w-3.5 h-3.5 mt-0.5 shrink-0 text-[var(--accent-blue)]" />
                  <span className="break-all">{s}</span>
                </li>
              ))}
            </ul>
          )}
        </div>

        {/* 3. 知识库同步健康度 */}
        {vaultStatus && (
          <div className="pt-2 border-t border-[var(--border)]/35">
            <div className="flex items-center justify-between text-[11px] font-medium text-[var(--text-dim)] mb-1.5">
              <span>知识库索引</span>
              <span className="text-[var(--text-muted)]">
                {syncedCount} / {vaultStatus.total} 正常
              </span>
            </div>
            {problemFiles.length === 0 ? (
              <p className="text-xs text-emerald-400/90">全部笔记同步健康</p>
            ) : (
              <ul className="space-y-1 max-h-32 overflow-y-auto">
                {problemFiles.slice(0, 8).map((pf) => (
                  <li
                    key={pf.path}
                    className="flex items-start gap-1.5 text-[11px] text-amber-400/90 leading-snug"
                  >
                    <AlertTriangle className="w-3 h-3 mt-0.5 shrink-0" />
                    <span className="break-all">
                      [{pf.sync_status}] {pf.path}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </aside>
  );
};
