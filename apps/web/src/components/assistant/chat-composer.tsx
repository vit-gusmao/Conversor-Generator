import { useRef, useState, type ClipboardEvent, type DragEvent, type FormEvent } from 'react';
import { Paperclip, Send, Square } from 'lucide-react';
import { Button } from '@/components/ui/button';
import type { ChatAttachment } from '@/services/assistant';
import { AttachmentChip } from './attachment-chip';

const ACCEPT = '.pdf,.png,.jpg,.jpeg,.webp,.tif,.tiff,.txt,.md,.csv,.json,.xlsx';
export function ChatComposer(props: {
  value: string; onChange: (value: string) => void; attachments: ChatAttachment[]; uploading?: boolean;
  uploadProgress?: number;
  showDropOverlay?: boolean;
  onFiles: (files: File[]) => void; onRemove: (id: string) => void; onRetry: (id: string) => void;
  onSend: () => void; onStop?: () => void; disabled?: boolean; streaming?: boolean;
}) {
  const [dragging, setDragging] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const acceptFiles = (files: FileList | File[]) => { if (files.length) props.onFiles(Array.from(files)); };
  const onDrop = (event: DragEvent) => { event.preventDefault(); event.stopPropagation(); setDragging(false); acceptFiles(event.dataTransfer.files); };
  const onPaste = (event: ClipboardEvent) => { const files = Array.from(event.clipboardData.files); if (files.length) { event.preventDefault(); acceptFiles(files); } };
  const onSubmit = (event: FormEvent) => { event.preventDefault(); props.onSend(); };
  const allReady = props.attachments.every((item) => item.status === 'ready');
  const sendBlocked = Boolean(props.disabled || props.uploading || !allReady || !props.value.trim());
  return <form onSubmit={onSubmit} onDrop={onDrop} onDragOver={(event) => { event.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onPaste={onPaste} className="relative space-y-2 border-t border-border/70 pt-3" aria-label="Escrever mensagem">
    {dragging && props.showDropOverlay !== false && <div className="absolute inset-0 z-10 grid place-items-center rounded-xl border-2 border-dashed border-accent bg-surface/95 text-sm font-medium">Solte os arquivos aqui</div>}
    {props.attachments.length > 0 && <div className="flex flex-wrap gap-2">{props.attachments.map((item) => <AttachmentChip key={item.attachment_id} item={item} onRemove={() => props.onRemove(item.attachment_id)} onRetry={() => props.onRetry(item.attachment_id)} />)}</div>}
    {props.uploading && <div role="status" className="space-y-1 text-xs text-muted-2"><div className="flex justify-between"><span>Enviando anexos…</span><span>{props.uploadProgress ?? 0}%</span></div><progress className="h-1.5 w-full accent-accent" max={100} value={props.uploadProgress ?? 0} aria-label="Progresso do envio dos anexos" /></div>}
    <div className="flex items-end gap-2">
      <input ref={picker} type="file" multiple accept={ACCEPT} className="sr-only" aria-label="Anexar arquivos" onChange={(event) => { acceptFiles(event.currentTarget.files ?? []); event.currentTarget.value = ''; }} />
      <Button type="button" variant="outline" size="icon" aria-label="Anexar arquivos" onClick={() => picker.current?.click()}><Paperclip aria-hidden="true" /></Button>
      <textarea aria-label="Mensagem" value={props.value} onChange={(event) => props.onChange(event.target.value)} rows={2} placeholder="Pergunte sobre os documentos…" className="min-h-10 flex-1 resize-none rounded-xl border border-border bg-surface-2 px-3 py-2 text-sm text-foreground" />
      {props.streaming ? <Button type="button" variant="secondary" onClick={props.onStop}><Square aria-hidden="true" />Parar</Button> : <Button type="submit" disabled={sendBlocked} title={!allReady ? 'Aguarde até os anexos ficarem prontos.' : undefined}><Send aria-hidden="true" />Enviar</Button>}
    </div>
    {!allReady && <p className="text-xs text-muted-2">Aguarde o processamento dos anexos antes de enviar.</p>}
  </form>;
}
