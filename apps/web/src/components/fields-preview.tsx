import { useQuery } from '@tanstack/react-query';

import { ErrorBlock, LoadingBlock } from '@/components/layout/states';
import { getFieldsPreview } from '@/services/conversions';
import { explainError } from '@/lib/errors';
import { formatNumber } from '@/lib/format';

import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';

export interface FieldsPreviewProps {
  conversionId: string;
  layout?: 'wide' | 'long';
}

/**
 * Prévia da planilha de campos (P2-T7): a mesma tabela que o .xlsx/.csv de
 * campos entregam, paginada pelo endpoint `/fields`.
 */
export function FieldsPreview({ conversionId, layout = 'wide' }: FieldsPreviewProps) {
  const query = useQuery({
    queryKey: ['fields-preview', conversionId, layout],
    queryFn: () => getFieldsPreview(conversionId, { layout, limit: 200 }),
    staleTime: 60_000,
    retry: 1,
  });

  if (query.isPending) {
    return <LoadingBlock label="Carregando campos" />;
  }
  if (query.isError) {
    return <ErrorBlock message={explainError(query.error)} onRetry={() => void query.refetch()} />;
  }
  if (query.data.total_fields === 0) {
    return (
      <p className="text-sm text-muted-2" role="status">
        Nenhum campo rótulo/valor foi detectado neste documento — os arquivos de campos sairão com
        o aviso correspondente.
      </p>
    );
  }

  const rows = query.data.rows;
  return (
    <div className="space-y-2">
      <p className="text-xs text-muted-2">
        {formatNumber(query.data.total_fields)} campo(s) · {formatNumber(query.data.total_rows)} registro(s) ·
        layout {query.data.layout === 'long' ? 'detalhe' : 'largo'}
      </p>
      <div className="overflow-auto rounded-xl border border-border" style={{ maxHeight: 420 }}>
        <Table>
          <TableHeader className="sticky top-0 z-10 bg-surface-2">
            <TableRow>
              {query.data.headers.map((header) => (
                <TableHead key={header}>{header}</TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.slice(0, 200).map((row, rowIndex) => (
              <TableRow key={rowIndex}>
                {row.map((cell, cellIndex) => (
                  <TableCell key={cellIndex}>{cell === null || cell === undefined ? '' : String(cell)}</TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      {query.data.total_rows > rows.length ? (
        <p className="text-xs text-muted-2">Mostrando {formatNumber(rows.length)} de {formatNumber(query.data.total_rows)} linha(s).</p>
      ) : null}
    </div>
  );
}
