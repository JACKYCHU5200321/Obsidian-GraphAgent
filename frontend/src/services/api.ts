/**
 * 后端 API 与 SSE 流式通信层（frontend/src/services/api.ts）。
 *
 * 【为什么要把所有 fetch 收口到这个文件？】
 * 1. API_BASE 统一从环境变量 VITE_API_BASE 读取（本地默认 http://127.0.0.1:8000），不再写死在组件里；
 * 2. UI 组件不再关心 HTTP 方法、JSON 序列化和 SSE 分帧解码细节，只管调用干净的异步函数。
 */
import type {
  ChatRequestPayload,
  ChatStreamCallbacks,
  HealthStatus,
  Message,
  SessionItem,
  VaultSyncStatus,
  VaultTree,
} from '../types/chat';

export const API_BASE = import.meta.env.VITE_API_BASE || 'http://127.0.0.1:8000';

/** 获取历史会话列表 */
export async function fetchSessionsApi(limit = 50, offset = 0): Promise<SessionItem[]> {
  const res = await fetch(`${API_BASE}/api/sessions?limit=${limit}&offset=${offset}`);
  if (!res.ok) throw new Error(`拉取会话列表失败 (${res.status})`);
  return res.json();
}

/** 新建会话 */
export async function createSessionApi(title = '新建知识会话'): Promise<SessionItem> {
  const res = await fetch(`${API_BASE}/api/sessions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title }),
  });
  if (!res.ok) throw new Error(`新建会话失败 (${res.status})`);
  return res.json();
}

/** 重命名会话（对接 Phase 2 新增的 PATCH /api/sessions/{id}） */
export async function renameSessionApi(sessionId: string, title: string): Promise<SessionItem> {
  const res = await fetch(`${API_BASE}/api/sessions/${sessionId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title }),
  });
  if (!res.ok) throw new Error(`重命名会话失败 (${res.status})`);
  return res.json();
}

/** 删除会话（后端会级联清理 LangGraph 聊天记忆） */
export async function deleteSessionApi(sessionId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/sessions/${sessionId}`, { method: 'DELETE' });
  if (!res.ok) throw new Error(`删除会话失败 (${res.status})`);
}

/** 拉取指定会话的历史消息 */
export async function fetchSessionHistoryApi(sessionId: string): Promise<Message[]> {
  const res = await fetch(`${API_BASE}/api/sessions/${sessionId}/history`);
  if (!res.ok) throw new Error(`拉取会话历史失败 (${res.status})`);
  return res.json();
}

/** 拉取已索引的 Vault 目录树 */
export async function fetchVaultTreeApi(): Promise<VaultTree> {
  const res = await fetch(`${API_BASE}/api/vault-tree`);
  if (!res.ok) throw new Error(`拉取目录树失败 (${res.status})`);
  return res.json();
}

/** 探测后端及 MongoDB / Qdrant 健康状态 */
export async function fetchHealthApi(): Promise<HealthStatus> {
  try {
    const res = await fetch(`${API_BASE}/api/health`);
    const data = await res.json();
    return {
      status: res.ok && data.status === 'ok' ? 'ok' : 'degraded',
      version: data.version,
    };
  } catch {
    return { status: 'offline' };
  }
}

/** 拉取知识库同步状态统计（synced / partial / error） */
export async function fetchVaultStatusApi(): Promise<VaultSyncStatus | null> {
  try {
    const res = await fetch(`${API_BASE}/api/vault/status`);
    if (!res.ok) return null;
    return res.json();
  } catch {
    return null;
  }
}

/**
 * 发起 POST /api/chat 并解析后端推送的 SSE 事件流。
 *
 * 后端会通过 `data: <JSON>` 推送 4 类载荷：
 * - { status }  : 阶段状态提示（检索/思考/联网搜索/图谱分析）
 * - { intent }  : 模式徽章（learning / organize）
 * - { sources } : 本次本地检索命中的笔记路径列表
 * - { text }    : 逐字答案增量片段
 */
export async function streamChatApi(
  payload: ChatRequestPayload,
  callbacks: ChatStreamCallbacks,
): Promise<void> {
  const response = await fetch(`${API_BASE}/api/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    let errMsg = `请求失败 (${response.status})`;
    try {
      const errBody = await response.json();
      if (errBody?.error?.message) errMsg = errBody.error.message;
    } catch {
      // 忽略非 JSON 错误体
    }
    throw new Error(errMsg);
  }

  if (!response.body) {
    throw new Error('后端未返回可读流');
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    // 最后一行可能跨 chunk 截断，留回 buffer 等下一块续上
    buffer = lines.pop() || '';

    for (const line of lines) {
      if (!line.startsWith('data: ')) continue;
      const dataStr = line.slice(6).trim();
      if (!dataStr) continue;

      try {
        const parsed = JSON.parse(dataStr);
        if (parsed.sources) {
          callbacks.onSources?.(parsed.sources);
        } else if (parsed.status) {
          callbacks.onStatus?.(parsed.status);
        } else if (parsed.intent) {
          callbacks.onIntent?.(parsed.intent);
        } else if (parsed.text) {
          callbacks.onText?.(parsed.text);
        }
      } catch {
        // 兜底：若某行不是合法 JSON，当作纯文本追加
        callbacks.onText?.(line.slice(6));
      }
    }
  }
}
