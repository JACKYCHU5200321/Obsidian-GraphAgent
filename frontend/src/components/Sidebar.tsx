/**
 * Gemini 风格历史会话侧边栏（frontend/src/components/Sidebar.tsx）。
 *
 * 升级亮点：
 * - 顶部大号「发起新对话」胶囊按钮 + 实时会话搜索框；
 * - 悬停支持「重命名」与「删除」；
 * - 底部展示知识库同步健康度摘要（已同步笔记数 / 异常提示）；
 * - 抽屉打开时配合柔和遮罩，点击聊天内容选字复制再也不会误关侧栏。
 */
import React, { useMemo, useState } from 'react';
import {
  AlertCircle,
  Check,
  Database,
  MessageSquare,
  Pencil,
  Plus,
  Search,
  Trash2,
  X,
} from 'lucide-react';
import type { SessionItem, VaultSyncStatus } from '../types/chat';

interface SidebarProps {
  sessions: SessionItem[];
  currentSessionId: string;
  isSidebarOpen: boolean;
  vaultStatus: VaultSyncStatus | null;
  onClose: () => void;
  onCreateSession: () => void;
  onSelectSession: (sessionId: string) => void;
  onRenameSession: (sessionId: string, newTitle: string) => Promise<void>;
  onDeleteSession: (sessionId: string) => void;
}

export const Sidebar: React.FC<SidebarProps> = ({
  sessions,
  currentSessionId,
  isSidebarOpen,
  vaultStatus,
  onClose,
  onCreateSession,
  onSelectSession,
  onRenameSession,
  onDeleteSession,
}) => {
  const [searchTerm, setSearchTerm] = useState('');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState('');

  // 按关键词过滤会话列表
  const filteredSessions = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    if (!q) return sessions;
    return sessions.filter((s) => (s.title || '').toLowerCase().includes(q));
  }, [searchTerm, sessions]);

  const startEditing = (e: React.MouseEvent, session: SessionItem) => {
    e.stopPropagation();
    setEditingId(session._id);
    setDraftTitle(session.title || '');
  };

  const cancelEditing = (e?: React.MouseEvent) => {
    e?.stopPropagation();
    setEditingId(null);
    setDraftTitle('');
  };

  const commitRename = async (e?: React.MouseEvent | React.FormEvent) => {
    e?.stopPropagation();
    const trimmed = draftTitle.trim();
    if (!editingId || !trimmed) {
      cancelEditing();
      return;
    }
    const targetId = editingId;
    setEditingId(null);
    await onRenameSession(targetId, trimmed);
  };

  const syncedCount = vaultStatus?.counts_by_status?.synced ?? 0;
  const problemCount = vaultStatus?.problem_files?.length ?? 0;

  return (
    <>
      {/* 柔和点击遮罩：仅在侧栏展开时显示，点击空白遮罩收起抽屉 */}
      {isSidebarOpen && (
        <div
          className="fixed inset-0 bg-black/25 backdrop-blur-[1px] z-40 transition-opacity"
          onClick={onClose}
        />
      )}

      {/* 左侧抽屉主体 */}
      <aside
        className={`fixed left-3 top-3 bottom-3 w-72 glass-panel rounded-[24px] z-50 flex flex-col overflow-hidden transition-all duration-300 ease-out ${
          isSidebarOpen ? 'translate-x-0 opacity-100' : '-translate-x-[120%] opacity-0 pointer-events-none'
        }`}
      >
        {/* 顶部标题与关闭 */}
        <div className="flex items-center justify-between px-4 pt-4 pb-2">
          <span className="text-xs font-semibold tracking-wide text-[var(--text-muted)]">对话历史</span>
          <button
            onClick={onClose}
            title="收起侧栏"
            className="p-1.5 rounded-full hover:bg-[var(--surface-2)] text-[var(--text-dim)] hover:text-[var(--text)] transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* 新建对话按钮 + 搜索框 */}
        <div className="px-3 pb-3 space-y-2">
          <button
            onClick={() => {
              onCreateSession();
              onClose();
            }}
            className="w-full flex items-center gap-2.5 py-2.5 px-4 bg-[var(--surface-2)] hover:bg-[var(--surface-3)] text-xs font-medium text-[var(--text-bright)] rounded-full border border-[var(--border)]/40 transition-all shadow-sm group"
          >
            <Plus className="w-4 h-4 text-[var(--accent-blue)] group-hover:rotate-90 transition-transform duration-200" />
            <span>发起新对话</span>
          </button>

          <div className="relative flex items-center">
            <Search className="w-3.5 h-3.5 text-[var(--text-dim)] absolute left-3 pointer-events-none" />
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="搜索历史会话..."
              className="w-full bg-[var(--surface)]/80 text-xs text-[var(--text)] placeholder-[var(--text-dim)] pl-8 pr-7 py-2 rounded-full border border-[var(--border)]/40 focus:outline-none focus:border-[var(--accent-blue)]/60 transition-colors"
            />
            {searchTerm && (
              <button
                onClick={() => setSearchTerm('')}
                className="absolute right-2.5 text-[var(--text-dim)] hover:text-[var(--text)]"
              >
                <X className="w-3 h-3" />
              </button>
            )}
          </div>
        </div>

        {/* 会话列表 */}
        <div className="flex-1 overflow-y-auto px-2.5 space-y-1">
          {filteredSessions.length === 0 ? (
            <div className="text-center py-8 text-xs text-[var(--text-dim)]">
              {searchTerm ? '没有匹配的会话' : '暂无历史会话'}
            </div>
          ) : (
            filteredSessions.map((s) => {
              const isActive = currentSessionId === s._id;
              const isEditing = editingId === s._id;

              return (
                <div
                  key={s._id}
                  onClick={() => {
                    if (!isEditing) {
                      onSelectSession(s._id);
                      onClose();
                    }
                  }}
                  className={`group flex items-center justify-between px-3 py-2.5 rounded-full cursor-pointer text-xs transition-all ${
                    isActive
                      ? 'bg-[var(--accent-blue)]/15 text-[var(--accent-blue)] font-medium'
                      : 'text-[var(--text-muted)] hover:bg-[var(--surface-2)]/70 hover:text-[var(--text)]'
                  }`}
                >
                  {isEditing ? (
                    <div className="flex items-center gap-1 flex-1" onClick={(e) => e.stopPropagation()}>
                      <input
                        autoFocus
                        value={draftTitle}
                        onChange={(e) => setDraftTitle(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') commitRename();
                          if (e.key === 'Escape') cancelEditing();
                        }}
                        className="flex-1 min-w-0 bg-[var(--surface)] text-[var(--text)] text-xs px-2.5 py-1 rounded-full border border-[var(--border)] focus:outline-none"
                      />
                      <button
                        onClick={commitRename}
                        title="保存"
                        className="p-1 text-emerald-400 hover:bg-[var(--surface)] rounded-full"
                      >
                        <Check className="w-3.5 h-3.5" />
                      </button>
                      <button
                        onClick={cancelEditing}
                        title="取消"
                        className="p-1 text-[var(--text-dim)] hover:bg-[var(--surface)] rounded-full"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ) : (
                    <>
                      <div className="flex items-center gap-2.5 truncate flex-1 mr-1">
                        <MessageSquare
                          className={`w-3.5 h-3.5 shrink-0 ${
                            isActive ? 'text-[var(--accent-blue)]' : 'text-[var(--text-dim)]'
                          }`}
                        />
                        <span className="truncate">{s.title || '未命名会话'}</span>
                      </div>
                      <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity shrink-0">
                        <button
                          onClick={(e) => startEditing(e, s)}
                          title="重命名"
                          className="p-1 text-[var(--text-dim)] hover:text-[var(--accent-blue)] hover:bg-[var(--surface)] rounded-full transition-colors"
                        >
                          <Pencil className="w-3 h-3" />
                        </button>
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            onDeleteSession(s._id);
                          }}
                          title="删除"
                          className="p-1 text-[var(--text-dim)] hover:text-rose-400 hover:bg-[var(--surface)] rounded-full transition-colors"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </>
                  )}
                </div>
              );
            })
          )}
        </div>

        {/* 底部知识库同步状态小卡 */}
        {vaultStatus && (
          <div className="m-3 p-3 rounded-2xl bg-[var(--surface)]/80 border border-[var(--border)]/40 text-[11px] space-y-1">
            <div className="flex items-center justify-between text-[var(--text-muted)]">
              <span className="flex items-center gap-1.5 font-medium">
                <Database className="w-3.5 h-3.5 text-[var(--accent-blue)]" />
                本地知识库
              </span>
              <span className="text-[var(--text-bright)] font-semibold">{syncedCount} 篇已同步</span>
            </div>
            {problemCount > 0 && (
              <div className="flex items-center gap-1 text-amber-400">
                <AlertCircle className="w-3 h-3 shrink-0" />
                <span>{problemCount} 篇存在异常或部分同步</span>
              </div>
            )}
          </div>
        )}
      </aside>
    </>
  );
};
