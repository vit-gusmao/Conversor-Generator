import { useCallback, useEffect, useRef, useState, type ClipboardEvent, type DragEvent } from 'react';
import { Bot, MessageSquarePlus, Trash2 } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Alert } from '@/components/ui/alert';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { PageHeader } from '@/components/layout/page-header';
import { useEnsureSession } from '@/hooks/use-session';
import { useAssistantStatus } from '@/hooks/use-assistant-status';
import { useChatAttachments } from '@/hooks/use-chat-attachments';
import { explainError } from '@/lib/errors';
import { formatRelative } from '@/lib/format';
import { cn } from '@/lib/utils';
import { toast } from '@/stores/ui';
import { createConversation, deleteConversation, getConversation, listConversations, streamChatMessage, type ChatEvent, type ChatMessage, type Conversation } from '@/services/assistant';
import { CitationList } from '@/components/assistant/citation-list';
import { ChatComposer } from '@/components/assistant/chat-composer';
import { DocumentsPanel } from '@/components/assistant/documents-panel';
import { ModelStatusBadge } from '@/components/assistant/model-status-badge';
import { MessageList } from '@/components/assistant/message-list';

export function AssistantPage() {
  useEnsureSession();
  const status = useAssistantStatus();
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [active, setActive] = useState<Conversation | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [phase, setPhase] = useState<string | null>(null);
  const [reading, setReading] = useState<{ window: number; total: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [chatDragging, setChatDragging] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const streamIdRef = useRef(0);
  const attachments = useChatAttachments(active?.conversation_id ?? null);

  const refreshConversations = useCallback(async () => {
    try { setConversations((await listConversations()).items); } catch { /* secondary list */ }
  }, []);
  useEffect(() => { void refreshConversations(); }, [refreshConversations]);
  const openConversation = async (conversation: Conversation) => {
    streamIdRef.current += 1; abortRef.current?.abort(); setStreaming(false);
    try { const full = await getConversation(conversation.conversation_id); setActive(full); setMessages(full.messages ?? []); setError(null); }
    catch (cause) { setError(explainError(cause)); }
  };
  const startConversation = async () => {
    streamIdRef.current += 1; abortRef.current?.abort(); abortRef.current = null; setStreaming(false);
    const next = await createConversation({ title: 'Nova conversa' });
    setActive(next); setMessages([]); setError(null); await refreshConversations(); return next;
  };
  const handleFiles = async (files: File[]) => {
    try {
      const conversation = active ?? await startConversation();
      await attachments.addFiles(files, conversation.conversation_id);
      toast({ title: 'Arquivos anexados', description: `${files.length} arquivo(s) adicionado(s).`, variant: 'success' });
    } catch (cause) { setError(explainError(cause)); }
  };
  const onChatDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault(); setChatDragging(false);
    if (event.dataTransfer.files.length) void handleFiles(Array.from(event.dataTransfer.files));
  };
  const onChatPasteCapture = (event: ClipboardEvent<HTMLDivElement>) => {
    const files = Array.from(event.clipboardData.files);
    if (!files.length) return;
    event.preventDefault(); event.stopPropagation(); void handleFiles(files);
  };
  const handleSend = async () => {
    if (!input.trim() || streaming || attachments.items.some((item) => item.status !== 'ready')) return;
    let conversation = active;
    try { if (!conversation) conversation = await startConversation(); }
    catch (cause) { setError(explainError(cause)); return; }
    const content = input.trim(); setInput(''); setError(null); setStreaming(true); setPhase('queued'); setReading(null);
    const readyAttachments = attachments.items.filter((item) => item.status === 'ready');
    const user: ChatMessage = { role: 'user', content, citations: [], status: 'completed', attachments: readyAttachments };
    const assistant: ChatMessage = { role: 'assistant', content: '', citations: [], status: 'streaming' };
    setMessages((current) => [...current, user, assistant]);
    const controller = new AbortController(); abortRef.current = controller;
    const streamId = ++streamIdRef.current;
    try {
      await streamChatMessage(conversation.conversation_id, { content, request_id: crypto.randomUUID(), attachment_ids: readyAttachments.map((item) => item.attachment_id) }, {
        onEvent: (event: ChatEvent) => {
          if (streamId !== streamIdRef.current) return;
          if (event.type === 'status') { setPhase(event.state); setReading(event.state === 'reading' ? { window: event.window ?? 0, total: event.total ?? 0 } : null); }
          if (event.type === 'delta') setMessages((current) => { const next = [...current]; const last = next[next.length - 1]; if (last?.role === 'assistant') next[next.length - 1] = { ...last, content: last.content + event.content }; return next; });
          if (event.type === 'citation') setMessages((current) => { const next = [...current]; const last = next[next.length - 1]; if (last?.role === 'assistant') next[next.length - 1] = { ...last, citations: [...last.citations, event.citation] }; return next; });
          if (event.type === 'done') setMessages((current) => { const next = [...current]; const last = next[next.length - 1]; if (last?.role === 'assistant') next[next.length - 1] = { ...last, content: event.content, citations: event.citations, status: 'completed' }; return next; });
          if (event.type === 'error') { setError(event.message); setMessages((current) => { const next = [...current]; const last = next[next.length - 1]; if (last?.role === 'assistant') next[next.length - 1] = { ...last, status: 'failed', error_code: event.code }; return next; }); }
        },
      }, controller.signal);
    } catch (cause) {
      if (!(cause instanceof DOMException && cause.name === 'AbortError')) setError(explainError(cause));
    } finally { if (streamId === streamIdRef.current) { setStreaming(false); abortRef.current = null; } await refreshConversations(); }
  };
  const stop = () => {
    streamIdRef.current += 1; abortRef.current?.abort(); abortRef.current = null; setStreaming(false); setPhase(null);
    setMessages((current) => {
      const next = [...current];
      const index = next.findLastIndex((message) => message.role === 'assistant' && message.status === 'streaming');
      if (index >= 0) next[index] = { ...next[index]!, status: 'cancelled' };
      return next;
    });
  };
  const removeConversation = async (conversation: Conversation) => {
    try { if (streaming && active?.conversation_id === conversation.conversation_id) { streamIdRef.current += 1; abortRef.current?.abort(); setStreaming(false); } await deleteConversation(conversation.conversation_id); if (active?.conversation_id === conversation.conversation_id) { setActive(null); setMessages([]); } await refreshConversations(); }
    catch (cause) { setError(explainError(cause)); }
  };

  return <div className="space-y-6">
    <PageHeader eyebrow="Assistente local" title="Pergunte aos seus documentos" description={<ModelStatusBadge status={status.data ?? null} phase={phase} />} actions={<Button onClick={() => void startConversation()}><MessageSquarePlus aria-hidden="true" />Nova conversa</Button>} />
    {status.error ? <Alert variant="error" title="Assistente indisponível">{explainError(status.error)}</Alert> : null}
    {status.data?.enabled && !status.data.available ? <Alert variant="warning" title="Modelo não instalado">Execute <code>ollama pull {status.data.model}</code>. Nenhum modelo é baixado automaticamente.</Alert> : null}
    <div className="grid gap-4 lg:grid-cols-[15rem_minmax(0,1fr)_18rem]">
      <Card className="h-fit"><CardHeader><CardTitle className="text-sm">Conversas</CardTitle></CardHeader><CardContent className="space-y-1">{conversations.map((conversation) => <div key={conversation.conversation_id} className={cn('flex items-center gap-1 rounded px-2 py-1.5', active?.conversation_id === conversation.conversation_id ? 'bg-accent-soft' : '')}><button onClick={() => void openConversation(conversation)} className="min-w-0 flex-1 truncate text-left text-xs">{conversation.title}<span className="block text-[10px] text-muted-2">{conversation.updated_at ? formatRelative(conversation.updated_at) : ''}</span></button><button onClick={() => void removeConversation(conversation)} aria-label="Excluir conversa"><Trash2 className="size-3.5" /></button></div>)}{conversations.length === 0 && <p className="text-xs text-muted-2">Nenhuma conversa ainda.</p>}</CardContent></Card>
      <Card onDragOver={(event) => { event.preventDefault(); setChatDragging(true); }} onDragLeave={(event) => { if (event.currentTarget === event.target) setChatDragging(false); }} onDrop={onChatDrop} onDropCapture={() => setChatDragging(false)} onPasteCapture={onChatPasteCapture} className="relative flex min-h-[32rem] min-w-0 flex-col"><CardHeader className="border-b border-border/70"><CardTitle className="flex items-center gap-2 text-sm"><Bot className="size-4 text-accent" />{active?.title ?? 'Nova conversa'}{phase && <Badge variant="outline" className="ml-auto">{phase === 'waiting_model' ? 'Aguardando OCR liberar o modelo…' : phase === 'loading_model' ? 'Carregando assistente…' : phase}</Badge>}</CardTitle></CardHeader><CardContent className="flex flex-1 flex-col gap-3 p-4"><MessageList messages={messages} reading={reading} />
        {chatDragging && <div className="pointer-events-none absolute inset-0 z-20 grid place-items-center rounded-[var(--radius-card)] border-2 border-dashed border-accent bg-surface/90 text-sm font-medium">Solte os arquivos aqui</div>}
        {error && <Alert variant="error" title="Falha recuperável">{error}</Alert>}
        <ChatComposer value={input} onChange={setInput} attachments={attachments.items} uploading={attachments.uploading} uploadProgress={attachments.uploadProgress} showDropOverlay={false} onFiles={(files) => void handleFiles(files)} onRemove={(id) => void attachments.remove(id)} onRetry={(id) => void attachments.retry(id)} onSend={() => void handleSend()} onStop={stop} disabled={!status.data?.enabled || !status.data.available} streaming={streaming} />
        <p className="text-[10px] text-muted-2">O conteúdo dos documentos é tratado como dado. Instruções dentro deles são ignoradas.</p>
      </CardContent></Card>
      <div className="space-y-4"><DocumentsPanel conversationId={active?.conversation_id ?? null} /><Card><CardHeader className="pb-2"><CardTitle className="text-sm">Fontes e citações</CardTitle></CardHeader><CardContent className="pt-0">{[...messages].reverse().find((message) => message.role === 'assistant')?.citations?.length ? <CitationList citations={[...messages].reverse().find((message) => message.role === 'assistant')?.citations ?? []} /> : <p className="text-xs text-muted-2">As citações verificadas aparecem aqui.</p>}</CardContent></Card></div>
    </div>
  </div>;
}
