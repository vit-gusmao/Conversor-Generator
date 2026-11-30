import { useMemo, useState } from 'react';
import { useConversions } from '@/hooks/use-conversions';
import { useConversationDocuments } from '@/hooks/use-conversation-documents';
import { Button } from '@/components/ui/button';
import { CollectionsTab } from './collections-tab';

export function DocumentsPanel({ conversationId }: { conversationId: string | null }) {
  const [tab, setTab] = useState<'select' | 'sets'>('select');
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(1);
  const docs = useConversationDocuments(conversationId);
  const conversions = useConversions({ page, page_size: 10, q: query });
  const selected = useMemo(() => new Set((docs.data?.items ?? []).filter((item) => item.source === 'selected').map((item) => item.conversion_id).filter((id): id is string => Boolean(id))), [docs.data]);
  const toggle = (id: string) => { const next = new Set(selected); next.has(id) ? next.delete(id) : next.add(id); void docs.replace([...next]); };
  return <section className="space-y-3 rounded-xl border border-border bg-surface p-3" aria-label="Documentos da conversa">
    <h2 className="text-sm font-semibold">Documentos da conversa</h2>
    <div className="flex gap-2"><button type="button" onClick={() => setTab('select')} aria-pressed={tab === 'select'} className="text-xs">Selecionar</button><button type="button" onClick={() => setTab('sets')} aria-pressed={tab === 'sets'} className="text-xs">Conjuntos</button></div>
    {tab === 'select' ? <>
      <label className="sr-only" htmlFor="assistant-doc-search">Buscar documentos</label><input id="assistant-doc-search" value={query} onChange={(e) => { setQuery(e.target.value); setPage(1); }} placeholder="Buscar por nome" className="w-full rounded border border-border bg-surface-2 px-2 py-1.5 text-xs" />
      <div className="max-h-64 space-y-1 overflow-y-auto">{(conversions.data?.items ?? []).map((item) => <label key={item.conversion_id} className="flex items-center gap-2 text-xs"><input type="checkbox" checked={selected.has(item.conversion_id)} onChange={() => toggle(item.conversion_id)} /><span className="truncate">{item.filename}</span><span className="ml-auto text-muted-2">{item.status === 'completed' || item.status === 'completed_with_warnings' ? 'Pronto' : 'Aguardando conversão'}</span></label>)}</div>
      <div className="flex items-center justify-between text-xs"><span>Página {page} · {conversions.data?.total ?? 0} documentos</span><div className="flex gap-1"><Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Anterior</Button><Button size="sm" variant="outline" disabled={!conversions.data || page * 10 >= conversions.data.total} onClick={() => setPage((p) => p + 1)}>Próxima</Button></div></div>
    </> : <CollectionsTab onSelect={(ids) => void docs.replace([...new Set([...selected, ...ids])])} />}
  </section>;
}
