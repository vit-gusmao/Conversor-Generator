import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import type { ChatMessage } from '@/services/assistant';

function citationLinkedMarkdown(message: ChatMessage): string {
  let content = message.content;
  for (const [index, citation] of (message.citations ?? []).entries()) {
    if (!citation.conversion_id || citation.page_number == null) continue;
    const marker = citation.marker ?? `[D${citation.index ?? index + 1} p.${citation.page_number}]`;
    const escaped = marker.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    content = content.replace(new RegExp(escaped, 'g'), `[${marker}](/conversions/${encodeURIComponent(citation.conversion_id)}/result?page=${citation.page_number})`);
  }
  return content;
}

export function MessageBubble({ message }: { message: ChatMessage }) {
  return <>
    {message.role === 'assistant' ? <div className="prose prose-sm max-w-none dark:prose-invert"><ReactMarkdown remarkPlugins={[remarkGfm]} skipHtml>{citationLinkedMarkdown(message) || (message.status === 'streaming' ? '…' : '')}</ReactMarkdown></div> : <><p className="whitespace-pre-wrap">{message.content}</p>{message.attachments?.length ? <div className="mt-2 flex flex-wrap gap-1">{message.attachments.map((item) => <span key={item.attachment_id} className="rounded border border-current/20 px-1.5 py-0.5 text-[10px]">📎 {item.filename}</span>)}</div> : null}</>}
    {message.status === 'failed' && <p className="mt-1 text-xs text-danger">Falhou</p>}
    {message.status === 'cancelled' && <p className="mt-1 text-xs text-warning">Cancelado</p>}
  </>;
}
