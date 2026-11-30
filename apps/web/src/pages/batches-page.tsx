import { Link } from 'react-router-dom';
import { ArrowRight, Package } from 'lucide-react';
import type { BatchSummary } from '@pdf2x/contracts';
import { DownloadAllMenu } from '@/components/bundles/download-all-menu';
import { PageHeader } from '@/components/layout/page-header';
import { EmptyBlock, ErrorBlock, LoadingBlock } from '@/components/layout/states';
import { BatchStatusBadge } from '@/components/batch-summary';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { useBatches } from '@/hooks/use-batch';
import { useEnsureSession } from '@/hooks/use-session';
import { explainError } from '@/lib/errors';
import { formatDateTime, formatNumber } from '@/lib/format';

export function BatchesPage() {
  useEnsureSession();
  const batches = useBatches(50);
  const items = batches.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Lotes" title="Seus lotes" description="Acompanhe cada envio e gere pacotes com os arquivos de um lote." />
      {batches.isError ? <ErrorBlock message={explainError(batches.error)} onRetry={() => void batches.refetch()} /> : batches.isPending ? <LoadingBlock label="Carregando lotes" /> : items.length === 0 ? <EmptyBlock icon={<Package className="size-6" aria-hidden="true" />} title="Nenhum lote ainda" description="Envie dois ou mais documentos para organizar um lote." action={<Button asChild><Link to="/">Enviar documentos</Link></Button>} /> : (
        <div className="space-y-3" aria-label="Lotes">
          {items.map((batch: BatchSummary) => (
            <Card key={batch.batch_id}>
              <CardContent className="flex flex-wrap items-center gap-3 p-4 sm:p-5">
                <div className="min-w-0 flex-1 space-y-1">
                  <p className="truncate font-medium text-foreground">{batch.name || `Lote ${batch.batch_id.slice(0, 8)}`}</p>
                  <p className="text-xs text-muted-2">{formatDateTime(batch.created_at)} · {formatNumber(batch.counts.total_items)} documentos · {formatNumber(batch.progress.finished_items)} concluídos</p>
                </div>
                <BatchStatusBadge status={batch.status} />
                <Button asChild variant="outline" size="sm"><Link to={`/batches/${batch.batch_id}`}>Abrir<ArrowRight aria-hidden="true" /></Link></Button>
                <DownloadAllMenu batchId={batch.batch_id} allowConsolidated={batch.status === 'completed' || batch.status === 'completed_with_errors'} />
              </CardContent>
            </Card>
          ))}
          {batches.hasNextPage ? <Button variant="outline" onClick={() => void batches.fetchNextPage()} disabled={batches.isFetchingNextPage}>{batches.isFetchingNextPage ? 'Carregando…' : 'Carregar mais lotes'}</Button> : null}
        </div>
      )}
    </div>
  );
}
