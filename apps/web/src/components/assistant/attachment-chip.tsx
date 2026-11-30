import { Loader2, RotateCcw, X } from 'lucide-react';
import type { ChatAttachment } from '@/services/assistant';

export function AttachmentChip({ item, onRemove, onRetry }: { item: ChatAttachment; onRemove: () => void; onRetry: () => void }) {
  const label = item.status === 'ready' ? 'Pronto' : item.status === 'failed' ? 'Falhou' : item.status === 'converting' ? 'Convertendo' : 'Enviando';
  return <div className="flex min-w-0 items-center gap-2 rounded-md border border-border bg-surface-2 px-2 py-1 text-xs" data-status={item.status}>
    {!['ready', 'failed'].includes(item.status) && <Loader2 className="size-3 shrink-0 animate-spin" aria-hidden="true" />}
    <span className="max-w-40 truncate" title={item.filename}>{item.filename}</span><span className="text-muted-2">{label}</span>
    {item.status === 'failed' && <button type="button" onClick={onRetry} aria-label={`Tentar de novo ${item.filename}`}><RotateCcw className="size-3" /></button>}
    <button type="button" onClick={onRemove} aria-label={`Remover ${item.filename}`}><X className="size-3" /></button>
  </div>;
}
