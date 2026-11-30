import { useState } from 'react';
import { Archive, ChevronDown, Download, FileSpreadsheet, Trash2, X } from 'lucide-react';
import type { BundleFormat } from '@pdf2x/contracts';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { DropdownMenu, DropdownMenuCheckboxItem, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu';
import { ConfirmDialog } from '@/components/confirm-dialog';
import { useCreateBundle } from '@/hooks/use-bundles';
import { explainError } from '@/lib/errors';
import { toast } from '@/stores/ui';

const ZIP_FORMATS: Array<{ format: BundleFormat; label: string }> = [
  { format: 'fields_xlsx', label: 'Planilhas de campos (.xlsx)' },
  { format: 'fields_csv', label: 'Campos (.csv)' },
  { format: 'xlsx', label: 'Excel completo (.xlsx)' },
  { format: 'txt', label: 'Texto (.txt)' },
  { format: 'csv', label: 'Tabelas (.csv)' },
  { format: 'original', label: 'PDFs originais' },
];

export function SelectionBar({
  selectedIds,
  onClear,
  onDelete,
}: {
  selectedIds: string[];
  onClear: () => void;
  onDelete: () => Promise<void>;
}) {
  const create = useCreateBundle();
  const [dialogOpen, setDialogOpen] = useState(false);
  const [formats, setFormats] = useState<BundleFormat[]>(['xlsx', 'txt', 'csv']);
  const [folders, setFolders] = useState(true);
  const [oneRowPerDocument, setOneRowPerDocument] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  if (selectedIds.length === 0) return null;

  async function startZip(requested: BundleFormat[], byFolder = folders) {
    if (!requested.length) return;
    try {
      await create.mutateAsync({
        conversion_ids: selectedIds,
        kind: 'zip',
        formats: requested,
        options: { folders_by_document: byFolder },
      });
      toast({ title: 'Pacote solicitado', description: 'O ZIP ficará disponível nesta tela quando terminar.', variant: 'info' });
      onClear();
      setDialogOpen(false);
    } catch (error) {
      toast({ title: 'Não foi possível gerar o ZIP', description: explainError(error), variant: 'error' });
    }
  }

  async function startConsolidated(format: 'xlsx' | 'csv') {
    try {
      await create.mutateAsync({
        conversion_ids: selectedIds,
        kind: 'consolidated',
        consolidated_format: format,
        options: { one_row_per_document: oneRowPerDocument, include_meta_columns: true },
      });
      toast({ title: 'Excel único solicitado', description: 'Você poderá baixar o arquivo quando a geração terminar.', variant: 'info' });
      onClear();
    } catch (error) {
      toast({ title: 'Não foi possível gerar o consolidado', description: explainError(error), variant: 'error' });
    }
  }

  return (
    <>
      <div className="fixed inset-x-0 bottom-0 z-40 border-t border-border bg-background/95 p-3 shadow-2xl backdrop-blur sm:p-4">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-2">
          <strong className="mr-auto text-sm">{selectedIds.length} selecionadas</strong>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button disabled={create.isPending}><Download aria-hidden="true" />Baixar<ChevronDown aria-hidden="true" /></Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuLabel>Baixar formatos</DropdownMenuLabel>
              {ZIP_FORMATS.map((item) => <DropdownMenuItem key={item.format} onSelect={() => void startZip([item.format])}>{item.label}</DropdownMenuItem>)}
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => setDialogOpen(true)}><Archive aria-hidden="true" />Vários formatos…</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="secondary" disabled={create.isPending}><FileSpreadsheet aria-hidden="true" />Gerar Excel único<ChevronDown aria-hidden="true" /></Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuLabel>Formato consolidado</DropdownMenuLabel>
              <DropdownMenuCheckboxItem checked={oneRowPerDocument} onCheckedChange={setOneRowPerDocument}>Uma linha por documento</DropdownMenuCheckboxItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => void startConsolidated('xlsx')}>Excel único (.xlsx)</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => void startConsolidated('csv')}>Excel único (.csv)</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          <Button variant="outline" onClick={() => setConfirmDelete(true)}><Trash2 aria-hidden="true" />Excluir</Button>
          <Button variant="ghost" size="icon" aria-label="Limpar seleção" onClick={onClear}><X aria-hidden="true" /></Button>
        </div>
      </div>
      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Vários formatos no ZIP</DialogTitle>
            <DialogDescription>O pacote reúne os arquivos disponíveis para cada conversão. Documentos ainda sem resultado serão listados como ignorados.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            {ZIP_FORMATS.map((item) => (
              <label key={item.format} className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={formats.includes(item.format)} onChange={(event) => setFormats((current) => event.target.checked ? [...current, item.format] : current.filter((value) => value !== item.format))} />
                {item.label}
              </label>
            ))}
            <label className="mt-2 flex items-center gap-2 text-sm"><input type="checkbox" checked={folders} onChange={(event) => setFolders(event.target.checked)} />Criar uma pasta por documento</label>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDialogOpen(false)}>Cancelar</Button>
            <Button onClick={() => void startZip(formats)} disabled={create.isPending || formats.length === 0}><Archive aria-hidden="true" />Gerar ZIP</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Excluir ${selectedIds.length} conversões?`}
        description="Os PDFs, resultados e artefatos de auditoria selecionados serão removidos. Esta ação não pode ser desfeita."
        confirmLabel="Excluir definitivamente"
        destructive
        onConfirm={async () => { await onDelete(); setConfirmDelete(false); }}
      />
    </>
  );
}
