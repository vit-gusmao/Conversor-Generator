import { useState } from 'react';
import type { ResultOverview } from '@pdf2x/contracts';
import {
  ChevronDown,
  Download,
  FileSpreadsheet,
  FileText,
  Loader2,
  RefreshCw,
  ShieldCheck,
  SlidersHorizontal,
  Table2,
} from 'lucide-react';
import { Link } from 'react-router-dom';

import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
  useCreateExport,
  useDownloadExcel,
  useDownloadExport,
  useExports,
} from '@/hooks/use-conversions';
import { useEnsureSession } from '@/hooks/use-session';
import { explainError } from '@/lib/errors';
import { basename } from '@/lib/format';
import { downloadBlob } from '@/lib/download';
import { toast } from '@/stores/ui';
import { ExportOptionsDialog } from '@/components/export-options-dialog';
import type { ConversionArtifact } from '@/services/conversions';

export interface ResultActionsProps {
  conversionId: string;
  overview: ResultOverview;
  filename: string;
}

const FORMAT_LABEL: Record<string, string> = {
  xlsx: 'Excel completo (.xlsx)',
  txt: 'Texto (.txt)',
  csv: 'Tabelas (.csv)',
  zip: 'Tabelas (.zip)',
  fields_xlsx: 'Planilha de campos (.xlsx)',
  fields_csv: 'Campos (.csv)',
};

/**
 * The single download bar (P6-A2/D2). Every artifact the backend produced is
 * offered here; a missing format shows the reason, disabled — or "gerar
 * agora" when the backend can build it on demand (TXT/CSV, never re-running
 * OCR).
 *
 * Fase A: Excel completo, Texto e Tabelas. The field formats
 * (`fields_xlsx`/`fields_csv`) join the menu in P2-T7.
 */
export function ResultActions({ conversionId, overview, filename }: ResultActionsProps) {
  useEnsureSession();
  const exportsQuery = useExports(conversionId);
  const downloadExcel = useDownloadExcel();
  const downloadExport = useDownloadExport(conversionId);
  const createExport = useCreateExport(conversionId);
  const [optionsOpen, setOptionsOpen] = useState(false);
  const [createdArtifacts, setCreatedArtifacts] = useState<ConversionArtifact[]>([]);

  const approved = [...(exportsQuery.data?.items ?? []), ...createdArtifacts].filter(
    (artifact) => artifact.publication_status === 'approved',
  );
  const byFormat = new Map(approved.map((artifact) => [artifact.format, artifact]));

  const hasExcel = overview.available_formats.includes('xlsx') || byFormat.has('xlsx');
  const txtArtifact = byFormat.get('txt');
  const csvArtifact = byFormat.get('csv') ?? byFormat.get('zip');
  const fieldsXlsxArtifact = byFormat.get('fields_xlsx');
  const fieldsCsvArtifact = byFormat.get('fields_csv');
  const hasTables = (overview.counts?.tables ?? 0) > 0;

  const base = basename(filename).replace(/\.[^.]+$/, '');
  const downloadsDisabled = overview.publication_status === 'quarantined';
  const loading = exportsQuery.isPending;

  function saveExcel() {
    downloadExcel.mutate(conversionId, {
      onSuccess: (blob) => {
        downloadBlob(blob, `${base}.xlsx`);
        toast({ title: 'Download iniciado', description: 'O arquivo .xlsx foi gerado.', variant: 'success' });
      },
      onError: (cause) => toast({ title: 'Falha no download', description: explainError(cause), variant: 'error' }),
    });
  }

  function saveExport(exportId: string, name: string) {
    downloadExport.mutate(exportId, {
      onSuccess: (blob) => {
        downloadBlob(blob, name);
        toast({ title: 'Download iniciado', description: name, variant: 'success' });
      },
      onError: (cause) => toast({ title: 'Falha no download', description: explainError(cause), variant: 'error' }),
    });
  }

  function generate(
    format: 'txt' | 'csv' | 'fields_xlsx' | 'fields_csv',
    options: Record<string, unknown> = {},
  ) {
    createExport.mutate(
      { format, options },
      {
        onSuccess: async (artifact) => {
          toast({
            title: `Exportação ${format.toUpperCase()} criada`,
            description: 'O artefato usa o texto já extraído, sem novo OCR.',
            variant: 'success',
          });
          const refreshed = await exportsQuery.refetch();
          const readyArtifact =
            artifact?.publication_status === 'approved'
              ? artifact
              : refreshed.data?.items.find(
                  (item) => item.format === format && item.publication_status === 'approved',
                );
          if (readyArtifact?.export_id) {
            setCreatedArtifacts((current) => [
              ...current.filter((item) => item.export_id !== readyArtifact.export_id),
              readyArtifact,
            ]);
            const extension = readyArtifact.format === 'zip'
              ? 'zip'
              : readyArtifact.format.replace(/^fields_/, '');
            saveExport(readyArtifact.export_id, `${base}.${extension}`);
          }
        },
        onError: (cause) => toast({ title: 'Falha ao exportar', description: explainError(cause), variant: 'error' }),
      },
    );
  }

  if (downloadsDisabled) {
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Button disabled>
          <Download aria-hidden="true" />
          Downloads indisponíveis
        </Button>
        <Button asChild variant="secondary">
          <Link to={`/conversions/${conversionId}/audit`}>
            <ShieldCheck aria-hidden="true" />
            Ver auditoria
          </Link>
        </Button>
      </div>
    );
  }

  if (exportsQuery.isError) {
    return (
      <div className="flex flex-wrap items-center gap-3" role="alert">
        <span className="text-sm text-danger">
          Não foi possível carregar os arquivos desta conversão. {explainError(exportsQuery.error)}
        </span>
        <Button variant="outline" onClick={() => void exportsQuery.refetch()}>
          <RefreshCw aria-hidden="true" />
          Tentar de novo
        </Button>
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button disabled={loading} aria-label="Baixar resultados">
            {loading ? (
              <Loader2 className="animate-spin motion-reduce:animate-none" aria-hidden="true" />
            ) : (
              <Download aria-hidden="true" />
            )}
            Baixar
            <ChevronDown aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="w-72">
          {/* Excel completo: workbook produzido pelo pipeline. Sem "gerar agora"
              porque ele só existe junto com o run. */}
          <DropdownMenuItem
            disabled={!hasExcel || downloadExcel.isPending}
            onSelect={() => {
              if (hasExcel) saveExcel();
            }}
          >
            <FileSpreadsheet aria-hidden="true" />
            <span className="flex-1">{FORMAT_LABEL.xlsx}</span>
            {!hasExcel && <span className="text-xs text-muted">indisponível</span>}
          </DropdownMenuItem>

          {txtArtifact ? (
            <DropdownMenuItem
              disabled={downloadExport.isPending}
              onSelect={() => saveExport(txtArtifact.export_id, `${base}.txt`)}
            >
              <FileText aria-hidden="true" />
              <span className="flex-1">{FORMAT_LABEL.txt}</span>
            </DropdownMenuItem>
          ) : (
            <DropdownMenuItem disabled={createExport.isPending} onSelect={() => generate('txt')}>
              <Download aria-hidden="true" />
              <span className="flex-1">Texto (.txt) — gerar agora</span>
            </DropdownMenuItem>
          )}

          {/* Plano 02/P2-T7: os formatos de campos são opções principais. */}
          <DropdownMenuItem
            disabled={createExport.isPending || downloadExport.isPending}
            onSelect={() =>
              fieldsXlsxArtifact
                ? saveExport(fieldsXlsxArtifact.export_id, `${base}.xlsx`)
                : generate('fields_xlsx')
            }
          >
            <FileSpreadsheet aria-hidden="true" />
            <span className="flex-1">Planilha de campos (.xlsx)</span>
          </DropdownMenuItem>
          <DropdownMenuItem
            disabled={createExport.isPending || downloadExport.isPending}
            onSelect={() =>
              fieldsCsvArtifact
                ? saveExport(fieldsCsvArtifact.export_id, `${base}.csv`)
                : generate('fields_csv')
            }
          >
            <Table2 aria-hidden="true" />
            <span className="flex-1">Campos (.csv)</span>
          </DropdownMenuItem>

          {csvArtifact ? (
            <DropdownMenuItem
              disabled={downloadExport.isPending}
              onSelect={() =>
                saveExport(
                  csvArtifact.export_id,
                  `${base}.${csvArtifact.format === 'zip' ? 'zip' : 'csv'}`,
                )
              }
            >
              <Table2 aria-hidden="true" />
              <span className="flex-1">{FORMAT_LABEL[csvArtifact.format]}</span>
            </DropdownMenuItem>
          ) : hasTables ? (
            <DropdownMenuItem disabled={createExport.isPending} onSelect={() => generate('csv')}>
              <Download aria-hidden="true" />
              <span className="flex-1">Tabelas (.csv) — gerar agora</span>
            </DropdownMenuItem>
          ) : (
            <DropdownMenuItem disabled>
              <Table2 aria-hidden="true" />
              <span className="flex-1">{FORMAT_LABEL.csv}</span>
              <span className="text-xs text-muted">sem tabelas neste documento</span>
            </DropdownMenuItem>
          )}

          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => setOptionsOpen(true)}>
            <SlidersHorizontal aria-hidden="true" />
            Gerar novamente com opções…
          </DropdownMenuItem>
          <DropdownMenuItem asChild>
            <Link to={`/conversions/${conversionId}/audit`}>
              <ShieldCheck aria-hidden="true" />
              Ver auditoria e evidências
            </Link>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <ExportOptionsDialog
        open={optionsOpen}
        onOpenChange={setOptionsOpen}
        onApply={(format, options) => {
          setOptionsOpen(false);
          generate(format, options);
        }}
      />
    </div>
  );
}
