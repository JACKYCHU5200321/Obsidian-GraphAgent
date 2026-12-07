/**
 * 前端核心领域类型定义（frontend/src/types/chat.ts）。
 *
 * 【为什么单独拆出 types 文件？】
 * 让 API 层、各个 UI 组件共享同一套 TypeScript 强类型契约，
 * 避免每个组件里重复声明 interface，改字段时编译器会自动提示所有受影响的地方。
 */

/** 单条聊天消息 */
export interface Message {
  role: 'user' | 'assistant';
  content: string;
  /** assistant 消息的模式徽章（learning / organize） */
  intent?: string;
}

/** Vault 目录树（供底部下拉框选择检索范围） */
export interface VaultTree {
  folders: string[];
  files: string[];
}

/** 左侧栏单个历史会话项（兼容后端 MongoDB 的 _id 字段） */
export interface SessionItem {
  _id: string;
  title: string;
  created_at?: number;
  updated_at: number;
}

/** 检索范围类型 */
export type ScopeType = 'all' | 'folder' | 'file' | 'none';

/** 模式覆盖选项 */
export type ModeOverride = 'auto' | 'learning' | 'organize';

/** 发起对话时的请求体（与后端 src/schemas/chat.py 的 ChatRequest 一一对应） */
export interface ChatRequestPayload {
  session_id: string;
  query: string;
  target_folder: string;
  selected_files: string[];
  force_intent: 'learning' | 'organize' | null;
  skip_retrieval: boolean;
}

/** SSE 流式回调集合 */
export interface ChatStreamCallbacks {
  onStatus?: (status: string) => void;
  onIntent?: (intent: string) => void;
  onSources?: (sources: string[]) => void;
  onText?: (deltaText: string) => void;
}

/** 后端健康检查结果（GET /api/health） */
export interface HealthStatus {
  status: 'ok' | 'degraded' | 'offline';
  version?: string;
}

/** 知识库同步健康总览（GET /api/vault/status） */
export interface VaultSyncStatus {
  total: number;
  counts_by_status: Record<string, number>;
  problem_files: Array<{
    path: string;
    sync_status: string;
    file_ext: string;
  }>;
}
