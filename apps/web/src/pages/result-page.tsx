import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowRight, Loader2, ShieldCheck } from 'lucide-react';

import { Alert } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { PageHeader } from '@/components/layout/page-header';
import { EmptyBlock, ErrorBlock, LoadingBlock } from '@/components/layout/states';
import { QualityBadge, StatusBadge } from '@/components/status-badge';
import { SheetPreview } from '@/components/sheet-preview';
import { SheetSelector, type SheetCatalog } from '@/components/sheet-selector';
import { ResultActions } from '@/components/result-actions';
import { FieldsPreview } from '@/components/fields-preview';
import { ResultSummaryLine } from '@/components/result-summary';
import { isTerminal } from '@pdf2x/contracts';

import { useConversion } from '@/hooks/use-conversions';
import { useResultOverview, useSheetPages, useSheets } from '@/hooks/use-results';
import { useEnsureSession } from '@/hooks/use-session';
import { explainError } from '@/lib/errors';
import { formatBytes } from '@/lib/format';

/**
 * Minimalist result screen: name, status, actions and ONE preview.
 *
 * Everything technical (hashes, engines, per-stage counts) lives behind
 * "Detalhes", and the audit trail keeps its own route. Nothing is removed from
 * the generated workbook: the screen only stops showing it all at once.
 */
export function ResultPage() {
  const { id = '' } = useParams<{ id: string }>();
  useEnsureSession();

  const conversionQuery = useConversion(id);
  const overviewQuery = useResultOverview(id);
  const [activeSheet, setActiveSheet] = useState<string | null>(null);
  // What the selector has loaded from the unfiltered sheet list (all pages so far).
  const [catalog, setCatalog] = useState<SheetCatalog | null>(null);

  const overview = overviewQuery.data;
  const conversion = conversionQuery.data;
  const sheetsQuery = useSheets(id, { limit: 50 }, Boolean(overview));
  const sheets = sheetsQuery.data?.items ?? [];
  // P6-A5/UI-13: the source pages shown in the caption come from the real
  // per-sheet provenance endpoint, not from an invented empty list.
  const activeSheetKnown = Boolean(overview && activeSheet);
  const sheetPagesQuery = useSheetPages(id, activeSheet, null, activeSheetKnown);
  const realSourcePages = sheetPagesQuery.data?.pages ?? [];
  // `SheetPreview` only needs name/kind/rows/columns to draw its caption; the
  // full page list lives behind the paginated provenance endpoint.
  const previewSheets = sheets.map((sheet) => ({
    name: sheet.name,
    kind: sheet.kind,
    rows: sheet.rows,
    columns: sheet.columns,
    source_pages: sheet.name === activeSheet ? realSourcePages : [],
    table_id: sheet.table_id,
  }));

  // The default sheet comes from the server. A selection falls back to it only
  // when the sheet is known to be absent: the whole catalog is loaded and the
  // name is not in it. A sheet merely beyond the first page is kept.
  useEffect(() => {
    if (!overview) return;
    if (activeSheet === null) {
      setActiveSheet(overview.default_sheet);
      return;
    }
    const knownMissing =
      catalog !== null &&
      catalog.exhausted &&
      catalog.names.length > 0 &&
      !catalog.names.includes(activeSheet);
    if (knownMissing) setActiveSheet(overview.default_sheet);
  }, [overview, activeSheet, catalog]);

  if (!id) {
    return (
      <ErrorBlock title="Resultado inválido" message="O identificador da conversão não foi informado." />
    );
  }

  const failed =
    conversion?.status === 'failed' ||
    conversion?.status === 'cancelled' ||
    overview?.status === 'failed' ||
    overview?.status === 'cancelled';
  // P6-A5/D3: an explicit processing state. While the conversion has not
  // reached a terminal status the result page polls (useResultOverview) and
  // never renders the "text only" copy or a stale preview.
  const processing =
    conversionQuery.isPending ||
    (conversion !== undefined && !isTerminal(conversion.status)) ||
    (overviewQuery.isPending && !overview);

  if (processing) {
    return (
      <div className="space-y-4">
        <PageHeader
          backTo={{ to: `/conversions/${id}`, label: 'Processamento' }}
          eyebrow="Resultado"
          title={conversion?.document.filename ?? `Conversão ${id}`}
        />
        <Card>
          <CardContent className="flex flex-wrap items-center gap-3 p-4 pt-4 sm:p-4">
            <Loader2
              className="size-5 animate-spin motion-reduce:animate-none text-accent"
              aria-hidden="true"
            />
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium text-foreground">Processando documento…</p>
              <p className="text-xs text-muted-2">
                A tela atualiza sozinha assim que o arquivo ficar pronto.
              </p>
            </div>
            <Button asChild variant="secondary">
              <Link to={`/conversions/${id}`}>
                <ArrowRight aria-hidden="true" />
                Ver processamento
              </Link>
            </Button>
          </CardContent>
        </Card>
      </div>
    );
  }

  if (overviewQuery.isPending) {
    return <LoadingBlock label="Carregando resultado" />;
  }

  if (failed && !overview) {
    return (
      <div className="space-y-4">
        <PageHeader
          backTo={{ to: `/conversions/${id}`, label: 'Processamento' }}
          eyebrow="Resultado"
          title="Esta conversão não gerou um arquivo"
          description={conversion?.document.filename}
        />
        <Alert
          variant="error"
          title={conversion?.error ? `Código: ${conversion.error.code}` : 'Falha no processamento'}
        >
          {conversion?.error?.message ?? explainError(overviewQuery.error)}
        </Alert>
        {conversion?.status === 'cancelled' ? (
          <Alert variant="warning">A conversão foi cancelada antes da geração do arquivo.</Alert>
        ) : null}
        <div className="flex flex-wrap gap-2">
          <Button asChild>
            <Link to={`/conversions/${id}/audit`}>
              <ShieldCheck aria-hidden="true" />
              Ver auditoria
            </Link>
          </Button>
          <Button asChild variant="secondary">
            <Link to={`/conversions/${id}`}>
              <ArrowRight aria-hidden="true" />
              Abrir processamento
            </Link>
          </Button>
        </div>
      </div>
    );
  }

  if (overviewQuery.isError || !overview) {
    return (
      <div className="space-y-4">
        <ErrorBlock
          title="Não foi possível carregar o resultado"
          message={explainError(overviewQuery.error)}
          onRetry={() => void overviewQuery.refetch()}
        />
        <p className="text-xs text-muted-2">
          Se a conversão ainda estiver em andamento, acompanhe em{' '}
          <Link className="text-accent hover:underline" to={`/conversions/${id}`}>
            processamento
          </Link>
          . A auditoria continua disponível em{' '}
          <Link className="text-accent hover:underline" to={`/conversions/${id}/audit`}>
            /audit
          </Link>
          .
        </p>
      </div>
    );
  }

  // UI-14: no silent "documento.pdf" fallback — the id-based name is explicit.
  const filename = conversion?.document.filename ?? `conversao-${id}`;
  const quarantined = overview.publication_status === 'quarantined';

  return (
    <div className="space-y-5">
      <PageHeader
        backTo={{ to: `/conversions/${id}`, label: 'Voltar' }}
        eyebrow="Resultado"
        title={filename}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={overview.status} />
            <QualityBadge quality={overview.quality} />
            {conversion ? (
              <span className="text-muted-2">{formatBytes(conversion.document.size_bytes)}</span>
            ) : null}
            {overview.partial ? <Badge variant="warning">Resultado parcial</Badge> : null}
          </span>
        }
        actions={<ResultActions conversionId={id} overview={overview} filename={filename} />}
      />

      {quarantined ? (
        <Alert variant="error" title="Artefato em quarentena">
          A auditoria final reprovou o arquivo gerado, então o download está bloqueado. O
          diagnóstico continua acessível.{' '}
          <Link className="font-medium underline" to={`/conversions/${id}/audit`}>
            Abrir auditoria
          </Link>
        </Alert>
      ) : null}

      {overview.partial && !quarantined ? (
        <Alert variant="warning" title="Resultado incompleto">
          {overview.pages_failed > 0
            ? `${overview.pages_failed} de ${overview.pages_total} página(s) não puderam ser processadas. O arquivo contém apenas o conteúdo recuperado.`
            : 'Alguns elementos do documento não puderam ser interpretados com confiança.'}{' '}
          <Link className="font-medium underline" to={`/conversions/${id}/audit?tab=pages`}>
            Ver páginas
          </Link>
        </Alert>
      ) : null}

      <ResultSummaryLine conversionId={id} overview={overview} />

      <Card>
        <CardHeader className="space-y-3 pb-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>Prévia</CardTitle>
            {overview.counts.sheets > 0 ? (
              <span className="text-xs text-muted-2">{overview.counts.sheets} aba(s) no arquivo</span>
            ) : null}
          </div>
          {overview.counts.sheets > 0 ? (
            <SheetSelector
              conversionId={id}
              value={activeSheet}
              onChange={setActiveSheet}
              onCatalogChange={setCatalog}
            />
          ) : null}
        </CardHeader>
        <CardContent className="pt-0">
          {overview.counts.sheets === 0 ? (
            <EmptyBlock
              title="Sem tabela para prévia"
              description="Este documento foi entregue apenas como texto; abra o arquivo TXT."
            />
          ) : (
            <SheetPreview
              conversionId={id}
              sheet={activeSheet}
              sheets={previewSheets}
              // The selector above is the only sheet control on this page.
              showSheetNavigation={false}
              runId={overview.run_id}
            />
          )}
        </CardContent>
      </Card>

      {/* P2-T7: prévia da planilha de campos (tabela larga). */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex flex-wrap items-center justify-between gap-2">
            Campos
            <span className="text-xs text-muted-2">
              "Rótulo: valor" vira coluna na planilha de campos
            </span>
          </CardTitle>
        </CardHeader>
        <CardContent className="pt-0">
          <FieldsPreview conversionId={id} layout="wide" />
        </CardContent>
      </Card>

      <details className="rounded-[var(--radius-card)] border border-border bg-surface/50">
        <summary className="cursor-pointer list-none px-4 py-3 text-sm font-medium text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
          Detalhes do documento
        </summary>
        <div className="space-y-3 border-t border-border px-4 py-3 text-xs text-muted">
          <dl className="grid gap-x-6 gap-y-1.5 sm:grid-cols-2">
            <div className="flex justify-between gap-3">
              <dt className="text-muted-2">Execução</dt>
              <dd className="truncate font-mono text-foreground/80">{overview.run_id}</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-muted-2">Publicação</dt>
              <dd>{overview.publication_status}</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-muted-2">Campos</dt>
              <dd>{overview.counts.fields}</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-muted-2">Avisos</dt>
              <dd>
                {overview.warning_counts.total} ({overview.warning_counts.error} erro(s))
              </dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-muted-2">Formatos</dt>
              <dd>{overview.available_formats.join(', ') || '—'}</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-muted-2">Aba inicial</dt>
              <dd className="truncate">{overview.default_sheet ?? '—'}</dd>
            </div>
          </dl>
          <p className="text-[11px] text-muted-2">
            Hashes, evidências por célula, motores e tempos por etapa ficam na{' '}
            <Link className="text-accent hover:underline" to={`/conversions/${id}/audit`}>
              auditoria
            </Link>
            .
          </p>
        </div>
      </details>
    </div>
  );
}
