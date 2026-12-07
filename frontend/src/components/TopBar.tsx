/**
 * Gemini 风格极简顶部状态栏（frontend/src/components/TopBar.tsx）。
 *
 * 设计意图（适配半屏伴学场景）：
 * - 左侧：菜单按钮 + CogniDuo 渐变品牌标识 + 当前锁定的检索范围药丸（一眼确认不会问错范围）；
 * - 右侧：服务健康状态灯（对接 /api/health）+ 刷新目录 + 主题切换 + 右侧上下文面板开关（带命中来源计数角标）。
 */
import React from 'react';
import {
  FileText,
  Folder,
  Globe,
  Menu,
  MessageCircle,
  Moon,
  PanelRight,
  Plus,
  RefreshCw,
  Sparkles,
  Sun,
} from 'lucide-react';
import type { HealthStatus, ScopeType } from '../types/chat';

interface TopBarProps {
  scopeType: ScopeType;
  selectedFolder: string;
  selectedFile: string;
  health: HealthStatus;
  sourcesCount: number;
  contextOpen: boolean;
  theme: 'dark' | 'light';
  onToggleSidebar: () => void;
  onCreateSession: () => void;
  onRefreshVault: () => void;
  onToggleTheme: () => void;
  onToggleContext: () => void;
}

export const TopBar: React.FC<TopBarProps> = ({
  scopeType,
  selectedFolder,
  selectedFile,
  health,
  sourcesCount,
  contextOpen,
  theme,
  onToggleSidebar,
  onCreateSession,
  onRefreshVault,
  onToggleTheme,
  onToggleContext,
}) => {
  // 计算当前检索范围的可读标签
  const scopeMeta = (() => {
    if (scopeType === 'folder') {
      return {
        icon: <Folder className="w-3 h-3 text-[var(--accent-blue)]" />,
        label: selectedFolder || '未选文件夹',
      };
    }
    if (scopeType === 'file') {
      const shortName = selectedFile ? selectedFile.split('/').pop() || selectedFile : '未选笔记';
      return {
        icon: <FileText className="w-3 h-3 text-[var(--accent-purple)]" />,
        label: shortName,
      };
    }
    if (scopeType === 'none') {
      return {
        icon: <MessageCircle className="w-3 h-3 text-[var(--text-dim)]" />,
        label: '直接问答',
      };
    }
    return {
      icon: <Globe className="w-3 h-3 text-[var(--accent-blue)]" />,
      label: '全局知识库',
    };
  })();

  const healthDotClass =
    health.status === 'ok'
      ? 'bg-emerald-400'
      : health.status === 'degraded'
        ? 'bg-amber-400'
        : 'bg-rose-400';

  const healthLabel =
    health.status === 'ok' ? '在线' : health.status === 'degraded' ? '部分降级' : '离线';

  return (
    <header className="h-14 shrink-0 px-3 md:px-5 flex items-center justify-between border-b border-[var(--border)]/35 bg-[var(--bg)]/65 backdrop-blur-md z-30">
      {/* 左侧：侧栏开关 + 品牌 Logo + 当前范围提示 */}
      <div className="flex items-center gap-2 min-w-0">
        <button
          onClick={onToggleSidebar}
          title="展开/收起会话侧栏"
          className="p-2 rounded-full hover:bg-[var(--surface-2)] text-[var(--text-muted)] hover:text-[var(--text-bright)] transition-colors"
        >
          <Menu className="w-4 h-4" />
        </button>

        <div className="flex items-center gap-2 select-none">
          <div className="w-6 h-6 rounded-lg gemini-orb flex items-center justify-center shadow-sm">
            <Sparkles className="w-3.5 h-3.5 text-white" />
          </div>
          <span className="text-[15px] font-semibold tracking-tight text-[var(--text-bright)]">
            CogniDuo
          </span>
        </div>

        {/* 当前范围药丸：在半屏学习时随时确认上下文 */}
        <div
          className="hidden sm:flex items-center gap-1.5 ml-2 px-2.5 py-1 rounded-full bg-[var(--surface)] border border-[var(--border)]/50 text-[11px] text-[var(--text-muted)] max-w-[180px]"
          title={`当前检索范围：${scopeMeta.label}`}
        >
          {scopeMeta.icon}
          <span className="truncate">{scopeMeta.label}</span>
        </div>
      </div>

      {/* 右侧：在线指示灯 + 快捷操作 */}
      <div className="flex items-center gap-1">
        <div
          className="hidden md:flex items-center gap-1.5 px-2.5 py-1 mr-1 rounded-full bg-[var(--surface)]/80 border border-[var(--border)]/40 text-[11px] text-[var(--text-dim)]"
          title={`后端服务状态：${healthLabel}`}
        >
          <span className={`w-1.5 h-1.5 rounded-full ${healthDotClass}`} />
          <span>{healthLabel}</span>
        </div>

        <button
          onClick={onCreateSession}
          title="新建对话"
          className="p-2 rounded-full hover:bg-[var(--surface-2)] text-[var(--text-muted)] hover:text-[var(--text-bright)] transition-colors"
        >
          <Plus className="w-4 h-4" />
        </button>

        <button
          onClick={onRefreshVault}
          title="刷新目录树与同步状态"
          className="p-2 rounded-full hover:bg-[var(--surface-2)] text-[var(--text-muted)] hover:text-[var(--text-bright)] transition-colors"
        >
          <RefreshCw className="w-4 h-4" />
        </button>

        <button
          onClick={onToggleTheme}
          title={theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'}
          className="p-2 rounded-full hover:bg-[var(--surface-2)] text-[var(--text-muted)] hover:text-[var(--text-bright)] transition-colors"
        >
          {theme === 'dark' ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
        </button>

        <button
          onClick={onToggleContext}
          title={contextOpen ? '收起上下文卡片' : '展开上下文卡片'}
          className={`relative p-2 rounded-full transition-colors ${
            contextOpen
              ? 'bg-[var(--surface-2)] text-[var(--accent-blue)]'
              : 'hover:bg-[var(--surface-2)] text-[var(--text-muted)] hover:text-[var(--text-bright)]'
          }`}
        >
          <PanelRight className="w-4 h-4" />
          {sourcesCount > 0 && (
            <span className="absolute -top-0.5 -right-0.5 min-w-[16px] h-4 px-1 rounded-full bg-[var(--accent-blue)] text-[#131314] text-[10px] font-semibold flex items-center justify-center">
              {sourcesCount}
            </span>
          )}
        </button>
      </div>
    </header>
  );
};
