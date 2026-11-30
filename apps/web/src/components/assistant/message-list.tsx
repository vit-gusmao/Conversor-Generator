import { MessageBubble } from './message-bubble';
import type { ChatMessage } from '@/services/assistant';
import { cn } from '@/lib/utils';

export function MessageList({ messages, reading }: { messages: ChatMessage[]; reading: { window: number; total: number } | null }) {
  return <div className="flex-1 space-y-4 overflow-y-auto" aria-live="polite">
    {messages.length ? messages.map((message, index) => <div key={`${message.role}-${index}`} className={cn('max-w-[95%] rounded-xl px-3 py-2 text-sm', message.role === 'user' ? 'ml-auto bg-accent text-accent-foreground' : 'bg-surface-2')}><MessageBubble message={message} /></div>) : <div className="grid min-h-[22rem] place-items-center text-center text-sm text-muted"><p>Anexe arquivos ou selecione documentos ao lado.<br />O assistente responde com citações por documento e página.</p></div>}
    {reading && <p role="status" className="text-xs text-muted-2">Lendo documentos {reading.window}/{reading.total}…</p>}
  </div>;
}
