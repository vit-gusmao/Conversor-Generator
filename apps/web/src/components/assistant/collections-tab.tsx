import { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import { useConversions } from '@/hooks/use-conversions';
import { addCollectionDocument, listCollectionDocuments, removeCollectionDocument, type ConversationDocument } from '@/services/assistant';
import { createCollection, deleteCollection, listCollections, type KnowledgeCollection } from '@/services/knowledge';

export function CollectionsTab({ onSelect }: { onSelect: (conversionIds: string[]) => void }) {
  const [collections, setCollections] = useState<KnowledgeCollection[]>([]);
  const [active, setActive] = useState('');
  const [members, setMembers] = useState<ConversationDocument[]>([]);
  const [name, setName] = useState('');
  const [conversionId, setConversionId] = useState('');
  const conversions = useConversions({ page: 1, page_size: 10 });
  const refresh = async () => { const result = await listCollections(); setCollections(result.items); setActive((old) => old || result.items[0]?.collection_id || ''); };
  useEffect(() => { void refresh(); }, []);
  useEffect(() => { if (active) void listCollectionDocuments(active).then((result) => setMembers(result.items)); else setMembers([]); }, [active]);
  const create = async () => { if (!name.trim()) return; const result = await createCollection({ name: name.trim(), scope: 'documents' }); setName(''); await refresh(); setActive(result.collection_id); };
  const add = async () => { if (!active || !conversionId) return; await addCollectionDocument(active, conversionId); setConversionId(''); setMembers((await listCollectionDocuments(active)).items); };
  return <div className="space-y-2">
    <div className="flex gap-1"><input value={name} onChange={(e) => setName(e.target.value)} placeholder="Novo conjunto" aria-label="Nome do conjunto" className="min-w-0 flex-1 rounded border border-border bg-surface-2 px-2 py-1 text-xs" /><Button size="sm" onClick={() => void create()}>Criar</Button></div>
    <select aria-label="Conjunto salvo" value={active} onChange={(e) => setActive(e.target.value)} className="w-full rounded border border-border bg-surface-2 px-2 py-1.5 text-xs"><option value="">Selecione um conjunto</option>{collections.map((item) => <option key={item.collection_id} value={item.collection_id}>{item.name}</option>)}</select>
    {active && <>
      <div className="flex gap-1"><select aria-label="Adicionar documento ao conjunto" value={conversionId} onChange={(e) => setConversionId(e.target.value)} className="min-w-0 flex-1 rounded border border-border bg-surface-2 px-2 py-1 text-xs"><option value="">Adicionar documento…</option>{(conversions.data?.items ?? []).map((item) => <option key={item.conversion_id} value={item.conversion_id}>{item.filename}</option>)}</select><Button size="sm" variant="secondary" onClick={() => void add()} disabled={!conversionId}>Adicionar</Button></div>
      <div className="max-h-36 space-y-1 overflow-auto">{members.map((item) => <div key={item.conversion_id} className="flex items-center gap-1 text-xs"><span className="min-w-0 flex-1 truncate">{item.label ?? item.conversion_id}</span><button type="button" className="text-danger hover:underline" aria-label={`Remover ${item.label ?? item.conversion_id} do conjunto`} onClick={async () => { if (!item.conversion_id) return; await removeCollectionDocument(active, item.conversion_id); setMembers((await listCollectionDocuments(active)).items); }}>Remover</button></div>)}</div>
      <div className="flex gap-2"><Button size="sm" variant="secondary" className="flex-1" onClick={() => onSelect(members.map((item) => item.conversion_id).filter((id): id is string => Boolean(id)))} disabled={!members.length}>Usar neste chat</Button><Button size="sm" variant="outline" onClick={async () => { await deleteCollection(active); setActive(''); await refresh(); }}>Excluir</Button></div>
    </>}
  </div>;
}
