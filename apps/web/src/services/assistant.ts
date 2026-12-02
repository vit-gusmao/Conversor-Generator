import { ApiError, apiFetch, authHeaders, buildUrl, fetchWithAuthRecovery } from '@/lib/api';
import type { AssistantStatus as ContractAssistantStatus, ChatAttachment as ContractChatAttachment, ChatDocument } from '@pdf2x/contracts';

export interface Citation {
  marker?: string;
  index?: number;
  chunk_id?: string;
  document_id?: string;
  doc_id?: string;
  document_name: string | null;
  run_id?: string | null;
  conversion_id?: string | null;
  revision_id?: string | null;
  page_number: number | null;
  excerpt: string;
  offset_start?: number;
  offset_end?: number;
  score?: number;
  token_count?: number;
}

export interface ChatMessage {
  message_id?: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  citations: Citation[];
  model?: string | null;
  status?: string;
  request_id?: string | null;
  error_code?: string | null;
  created_at?: string | null;
  attachments?: ChatAttachment[];
}

export interface Conversation {
  conversation_id: string;
  title: string;
  collection_id: string | null;
  document_id: string | null;
  run_id: string | null;
  model: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  messages?: ChatMessage[];
}

export interface ModelStatus {
  enabled: boolean;
  provider: string;
  host: string;
  model: string;
  available: boolean;
  server_version: string | null;
  digest: string | null;
  context_tokens: number;
  max_output_tokens: number;
  max_concurrent: number;
  embedding_model: string;
  local: boolean;
  installed_models: string[];
}

export type AssistantStatus = ContractAssistantStatus;
export type ChatAttachment = ContractChatAttachment;
export type ConversationDocument = ChatDocument;

export type ChatEvent =
  | { type: 'status'; state: string; message?: string; sequence?: number; window?: number; total?: number; desde?: string }
  | { type: 'delta'; content: string; sequence?: number }
  | { type: 'citation'; citation: Citation; sequence?: number }
  | { type: 'done'; content: string; citations: Citation[]; abstained?: boolean; replayed?: boolean }
  | { type: 'error'; code: string; message: string; sequence?: number };

export async function getModelStatus(): Promise<ModelStatus> {
  return apiFetch<ModelStatus>('/models/status');
}

export async function getAssistantStatus(): Promise<AssistantStatus> {
  return apiFetch<AssistantStatus>('/assistant/status');
}

export async function listChatAttachments(conversationId: string): Promise<{ items: ChatAttachment[] }> {
  return apiFetch(`/chat/conversations/${encodeURIComponent(conversationId)}/attachments`);
}

export async function uploadChatAttachments(conversationId: string, files: File[], onProgress?: (percent: number) => void): Promise<{ items: ChatAttachment[] }> {
  if (files.length < 1 || files.length > 10) throw new Error('Anexe de 1 a 10 arquivos por vez.');
  const data = new FormData();
  files.forEach((file) => data.append('files', file, file.name));
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open('POST', buildUrl(`/chat/conversations/${encodeURIComponent(conversationId)}/attachments`));
    request.setRequestHeader('Accept', 'application/json');
    Object.entries(authHeaders()).forEach(([key, value]) => request.setRequestHeader(key, value));
    request.responseType = 'json';
    request.upload.onprogress = (event) => { if (event.lengthComputable) onProgress?.(Math.min(100, Math.round(event.loaded * 100 / event.total))); };
    request.onerror = () => reject(new ApiError({ code: 'NETWORK_ERROR', message: 'Não foi possível enviar os anexos.', status: 0 }));
    request.onload = () => {
      if (request.status >= 200 && request.status < 300) resolve(request.response as { items: ChatAttachment[] });
      else {
        const error = request.response as { error?: { code?: string; message?: string } } | null;
        reject(new ApiError({ code: error?.error?.code ?? `HTTP_${request.status}`, message: error?.error?.message ?? 'O assistente não pôde processar o anexo.', status: request.status }));
      }
    };
    request.send(data);
  });
}

export async function removeChatAttachment(conversationId: string, attachmentId: string): Promise<void> {
  await apiFetch<void>(`/chat/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}`, { method: 'DELETE' });
}

export async function retryChatAttachment(conversationId: string, attachmentId: string): Promise<ChatAttachment> {
  return apiFetch<ChatAttachment>(`/chat/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}/retry`, { method: 'POST' });
}

export async function listConversationDocuments(conversationId: string): Promise<{ items: ConversationDocument[] }> {
  return apiFetch(`/chat/conversations/${encodeURIComponent(conversationId)}/documents`);
}

export async function replaceConversationDocuments(conversationId: string, conversionIds: string[]): Promise<{ items: ConversationDocument[] }> {
  return apiFetch(`/chat/conversations/${encodeURIComponent(conversationId)}/documents`, {
    method: 'PUT', json: { documents: conversionIds.map((conversion_id) => ({ conversion_id })) },
  });
}

export async function listCollectionDocuments(collectionId: string): Promise<{ items: ConversationDocument[]; total: number }> {
  return apiFetch(`/knowledge/collections/${encodeURIComponent(collectionId)}/documents`);
}

export async function addCollectionDocument(collectionId: string, conversionId: string): Promise<unknown> {
  return apiFetch(`/knowledge/collections/${encodeURIComponent(collectionId)}/documents`, { method: 'POST', json: { conversion_id: conversionId } });
}

export async function removeCollectionDocument(collectionId: string, conversionId: string): Promise<void> {
  await apiFetch<void>(`/knowledge/collections/${encodeURIComponent(collectionId)}/documents/${encodeURIComponent(conversionId)}`, { method: 'DELETE' });
}

async function responseError(response: Response): Promise<ApiError> {
  let code = `HTTP_${response.status}`;
  let message = 'O assistente não pôde processar a solicitação.';
  try {
    const parsed = await response.json() as { error?: { code?: string; message?: string } };
    code = parsed.error?.code ?? code; message = parsed.error?.message ?? message;
  } catch { /* retain HTTP fallback */ }
  return new ApiError({ code, message, status: response.status });
}

export async function listConversations(): Promise<{ items: Conversation[]; total: number }> {
  return apiFetch<{ items: Conversation[]; total: number }>('/chat/conversations');
}

export async function createConversation(input: {
  title?: string;
  collection_id?: string | null;
  document_id?: string | null;
  run_id?: string | null;
}): Promise<Conversation> {
  return apiFetch<Conversation>('/chat/conversations', { method: 'POST', json: input });
}

export async function getConversation(id: string): Promise<Conversation> {
  return apiFetch<Conversation>(`/chat/conversations/${encodeURIComponent(id)}`);
}

export async function deleteConversation(id: string): Promise<void> {
  await apiFetch<void>(`/chat/conversations/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

/**
 * POST + streaming SSE. `EventSource` cannot send a body or an Authorization
 * header, so the stream is read from `fetch` and parsed incrementally.
 */
export async function streamChatMessage(
  conversationId: string,
  body: { content: string; request_id?: string; collection_id?: string | null; top_k?: number; attachment_ids?: string[] },
  handlers: { onEvent: (event: ChatEvent) => void },
  signal?: AbortSignal,
): Promise<void> {
  let response: Response;
  try {
    response = await fetchWithAuthRecovery(
      buildUrl(`/chat/conversations/${encodeURIComponent(conversationId)}/messages`),
      {
        method: 'POST',
        headers: {
          ...authHeaders(),
          Accept: 'text/event-stream',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(body),
        signal,
      },
    );
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === 'AbortError') throw cause;
    throw new ApiError({
      code: 'NETWORK_ERROR',
      message: 'Não foi possível contatar o assistente local.',
      status: 0,
      details: { cause: cause instanceof Error ? cause.message : String(cause) },
    });
  }

  if (!response.ok) {
    throw await responseError(response);
  }

  const reader = response.body?.getReader();
  if (!reader) {
    throw new ApiError({ code: 'STREAM_UNAVAILABLE', message: 'O stream não está disponível.', status: 0 });
  }
  const decoder = new TextDecoder();
  let buffer = '';
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.indexOf('\n\n');
    while (boundary >= 0) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const data = block
        .split(/\r?\n/)
        .filter((line) => line.startsWith('data:'))
        .map((line) => line.slice(5).trim())
        .join('');
      if (data) {
        try {
          handlers.onEvent(JSON.parse(data) as ChatEvent);
        } catch {
          // ignore malformed frames; the next one may be valid
        }
      }
      boundary = buffer.indexOf('\n\n');
    }
  }
}
