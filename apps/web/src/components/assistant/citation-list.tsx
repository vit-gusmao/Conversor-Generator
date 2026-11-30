import { Link } from 'react-router-dom';
import type { Citation } from '@/services/assistant';

export function CitationList({ citations }: { citations: Citation[] }) {
  if (!citations.length) return null;
  return <div className="mt-2 flex flex-wrap gap-2">{citations.map((citation, i) => {
    const marker = (citation as Citation & { marker?: string }).marker ?? `[D${i + 1} p.${citation.page_number ?? 1}]`;
    return citation.conversion_id ? <Link key={`${marker}-${i}`} to={`/conversions/${citation.conversion_id}/result?page=${citation.page_number ?? 1}`} className="rounded bg-surface-3 px-1.5 py-0.5 text-xs text-accent hover:underline" title={citation.excerpt}>{marker}</Link> : <span key={`${marker}-${i}`} className="text-xs text-muted-2" title={citation.excerpt}>{marker} · citação não verificada</span>;
  })}</div>;
}
