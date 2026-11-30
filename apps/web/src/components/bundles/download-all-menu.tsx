import { Archive, ChevronDown, FileSpreadsheet } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu';
import { useCreateBundle } from '@/hooks/use-bundles';
import { explainError } from '@/lib/errors';
import { toast } from '@/stores/ui';

export function DownloadAllMenu({ batchId, allowConsolidated = true }: { batchId: string; allowConsolidated?: boolean }) {
  const create = useCreateBundle();
  async function zip(formats: Array<'txt' | 'fields_xlsx' | 'fields_csv' | 'xlsx' | 'csv' | 'original'>) {
    try {
      await create.mutateAsync({ batch_id: batchId, kind: 'zip', formats, options: { folders_by_document: true } });
      toast({ title: 'ZIP solicitado', description: 'Acompanhe a geração do pacote nesta tela.', variant: 'info' });
    } catch (error) { toast({ title: 'Falha ao gerar ZIP', description: explainError(error), variant: 'error' }); }
  }
  async function consolidated(format: 'xlsx' | 'csv') {
    try {
      await create.mutateAsync({ batch_id: batchId, kind: 'consolidated', consolidated_format: format });
      toast({ title: 'Excel único solicitado', description: 'Acompanhe a geração do arquivo nesta tela.', variant: 'info' });
    } catch (error) { toast({ title: 'Falha ao gerar Excel único', description: explainError(error), variant: 'error' }); }
  }
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild><Button variant="secondary" disabled={create.isPending}><Archive aria-hidden="true" />Baixar tudo<ChevronDown aria-hidden="true" /></Button></DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuLabel>Arquivos por documento</DropdownMenuLabel>
        <DropdownMenuItem onSelect={() => void zip(['xlsx', 'txt', 'csv'])}>Planilha, texto e tabelas</DropdownMenuItem>
        <DropdownMenuItem onSelect={() => void zip(['fields_xlsx', 'fields_csv'])}>Arquivos de campos</DropdownMenuItem>
        <DropdownMenuItem onSelect={() => void zip(['original'])}>PDFs originais</DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => void zip(['xlsx', 'txt', 'csv', 'fields_xlsx', 'fields_csv', 'original'])}>Todos os formatos</DropdownMenuItem>
        {allowConsolidated ? <>
          <DropdownMenuSeparator />
          <DropdownMenuLabel>Excel único com os documentos do lote</DropdownMenuLabel>
          <DropdownMenuItem onSelect={() => void consolidated('xlsx')}><FileSpreadsheet aria-hidden="true" />Gerar .xlsx</DropdownMenuItem>
          <DropdownMenuItem onSelect={() => void consolidated('csv')}>Gerar .csv</DropdownMenuItem>
        </> : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
