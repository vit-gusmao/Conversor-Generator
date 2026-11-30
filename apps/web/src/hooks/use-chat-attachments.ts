import { useCallback, useEffect, useRef, useState } from 'react';
import {
  listChatAttachments, removeChatAttachment, retryChatAttachment, uploadChatAttachments,
  type ChatAttachment,
} from '@/services/assistant';

const TERMINAL = new Set(['ready', 'failed']);
const ACCEPTED = new Set(['pdf', 'png', 'jpg', 'jpeg', 'webp', 'tif', 'tiff', 'txt', 'md', 'csv', 'json', 'xlsx']);

export function useChatAttachments(conversationId: string | null) {
  const [items, setItems] = useState<ChatAttachment[]>([]);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const localMutationVersion = useRef(0);
  const shouldPoll = items.some((item) => !TERMINAL.has(item.status));
  const refresh = useCallback(async () => {
    if (!conversationId) { setItems([]); return; }
    const version = localMutationVersion.current;
    const result = await listChatAttachments(conversationId);
    if (version === localMutationVersion.current) setItems(result.items);
  }, [conversationId]);

  useEffect(() => {
    let cancelled = false;
    if (!conversationId) { setItems([]); return; }
    const poll = async () => {
      const version = localMutationVersion.current;
      try {
        const result = await listChatAttachments(conversationId);
        if (!cancelled && version === localMutationVersion.current) setItems(result.items);
        if (!cancelled && result.items.some((item) => !TERMINAL.has(item.status))) timer = setTimeout(poll, 1500);
      } catch { if (!cancelled) timer = setTimeout(poll, 5000); }
    };
    let timer: ReturnType<typeof setTimeout>;
    void poll();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [conversationId]);

  const addFiles = useCallback(async (files: File[], targetConversationId: string | null = conversationId) => {
    if (!targetConversationId || !files.length) return;
    const allowed = files.filter((file) => ACCEPTED.has(file.name.split('.').pop()?.toLowerCase() ?? ''));
    if (allowed.length !== files.length) throw new Error('Tipos aceitos: PDF, imagem, TXT, MD, CSV, JSON e XLSX.');
    if (allowed.length > 10) throw new Error('Anexe no máximo 10 arquivos por mensagem.');
    if (allowed.some((file) => file.size > 50 * 1024 * 1024)) throw new Error('Cada anexo pode ter no máximo 50 MiB.');
    const existingCount = targetConversationId === conversationId ? items.length : 0;
    if (existingCount + allowed.length > 30) throw new Error('O limite é de 30 anexos por conversa.');
    localMutationVersion.current += 1;
    setUploading(true);
    setUploadProgress(0);
    try {
      const result = await uploadChatAttachments(targetConversationId, allowed, setUploadProgress);
      setItems((old) => {
        const current = targetConversationId === conversationId ? old : [];
        const byId = new Map(current.map((item) => [item.attachment_id, item]));
        for (const item of result.items) byId.set(item.attachment_id, item);
        return [...byId.values()];
      });
    }
    finally { localMutationVersion.current += 1; setUploading(false); setUploadProgress(0); }
  }, [conversationId, items.length]);
  const remove = useCallback(async (id: string) => {
    if (!conversationId) return;
    await removeChatAttachment(conversationId, id); setItems((old) => old.filter((item) => item.attachment_id !== id));
  }, [conversationId]);
  const retry = useCallback(async (id: string) => {
    if (!conversationId) return;
    const updated = await retryChatAttachment(conversationId, id);
    setItems((old) => old.map((item) => item.attachment_id === id ? updated : item));
  }, [conversationId]);
  return { items, uploading, uploadProgress, addFiles, remove, retry, refresh, ready: items.every((item) => item.status === 'ready'), pending: items.some((item) => !TERMINAL.has(item.status)) };
}
