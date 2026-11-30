import { useEffect, useState } from 'react';
import { Check, Download, Loader2, X } from 'lucide-react';
import { useBundles } from '@/hooks/use-bundles';
import { activeBundleIds, downloadBundle, untrackBundle } from '@/services/bundles';
import { downloadBlob } from '@/lib/download';
import { explainError } from '@/lib/errors';
import { Button } from '@/components/ui/button';
import { Progress } from '@/components/ui/progress';
import { toast } from '@/stores/ui';

export function BundleProgressToast() {
  const bundles = useBundles();
  const [tracked, setTracked] = useState<string[]>(() => activeBundleIds());
  const visible = (bundles.data?.items ?? []).filter((bundle) => tracked.includes(bundle.bundle_id));

  useEffect(() => {
    setTracked(activeBundleIds());
  }, [bundles.data]);

  if (visible.length === 0) return null;

  async function manualDownload(id: string, filename: string) {
    try {
      const blob = await downloadBundle(id);
      downloadBlob(blob, filename);
    } catch (error) {
      toast({ title: 'Não foi possível baixar o pacote', description: explainError(error), variant: 'error' });
    }
  }

  return (
    <aside aria-label="Pacotes gerados" className="fixed bottom-20 right-4 z-40 w-[min(28rem,calc(100vw-2rem))] space-y-2">
      {visible.map((bundle) => (
        <div key={bundle.bundle_id} className="rounded-xl border border-border bg-surface p-4 shadow-2xl" role="status">
          <div className="flex items-start gap-3">
            {bundle.status === 'ready' ? <Check className="mt-0.5 size-4 text-success" aria-hidden="true" /> : bundle.status === 'queued' || bundle.status === 'running' ? <Loader2 className="mt-0.5 size-4 animate-spin motion-reduce:animate-none" aria-hidden="true" /> : null}
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold">{bundle.status === 'ready' ? 'Pacote pronto' : bundle.status === 'failed' ? 'Falha ao gerar pacote' : bundle.status === 'cancelled' ? 'Pacote cancelado' : 'Gerando pacote…'}</p>
              <p className="truncate text-xs text-muted">{bundle.filename ?? (bundle.kind === 'zip' ? 'ZIP de conversões' : `Excel único (${bundle.consolidated_format ?? 'xlsx'})`)}</p>
              {bundle.status === 'queued' || bundle.status === 'running' ? <Progress value={bundle.progress * 100} aria-label={`Progresso do pacote: ${Math.round(bundle.progress * 100)}%`} className="mt-2 h-1.5" /> : null}
              {bundle.included_count || bundle.skipped.length ? <p className="mt-1 text-xs text-muted-2">{bundle.included_count} incluídos · {bundle.skipped.length} ignorados</p> : null}
            </div>
            {bundle.status === 'ready' && bundle.filename ? <Button size="sm" variant="secondary" onClick={() => void manualDownload(bundle.bundle_id, bundle.filename!)}><Download aria-hidden="true" />Baixar</Button> : null}
            <Button size="icon" variant="ghost" aria-label="Dispensar aviso do pacote" onClick={() => { untrackBundle(bundle.bundle_id); setTracked(activeBundleIds()); }}><X aria-hidden="true" /></Button>
          </div>
        </div>
      ))}
    </aside>
  );
}
