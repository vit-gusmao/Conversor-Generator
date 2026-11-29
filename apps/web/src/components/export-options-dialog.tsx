import { useState } from 'react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';

export type ExportOptionsFormat = 'txt' | 'csv';

export interface ExportOptionsDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onApply: (format: ExportOptionsFormat, options: Record<string, unknown>) => void;
}

/**
 * Regeneration options for TXT/CSV (P6-A2/D2). These are applied when the
 * artifact is created — the stored IR is re-rendered, OCR is never re-run.
 */
export function ExportOptionsDialog({ open, onOpenChange, onApply }: ExportOptionsDialogProps) {
  const [format, setFormat] = useState<ExportOptionsFormat>('csv');
  const [newline, setNewline] = useState('lf');
  const [pageSeparator, setPageSeparator] = useState('form_feed');
  const [csvProfile, setCsvProfile] = useState('interoperable');

  function apply() {
    if (format === 'txt') {
      onApply('txt', { newline, page_separator: pageSeparator });
      return;
    }
    onApply('csv', { csv_profile: csvProfile });
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Gerar novamente com opções</DialogTitle>
          <DialogDescription>
            O arquivo é montado a partir do texto e das tabelas já extraídos — nada é reprocessado.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-4 py-2">
          <div className="grid gap-2">
            <label htmlFor="export-format" className="text-sm text-muted">Formato</label>
            <Select value={format} onValueChange={(value) => setFormat(value as ExportOptionsFormat)}>
              <SelectTrigger id="export-format">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="csv">Tabelas (.csv)</SelectItem>
                <SelectItem value="txt">Texto (.txt)</SelectItem>
              </SelectContent>
            </Select>
          </div>

          {format === 'txt' ? (
            <>
              <div className="grid gap-2">
                <label htmlFor="txt-newline" className="text-sm text-muted">Quebra de linha</label>
                <Select value={newline} onValueChange={setNewline}>
                  <SelectTrigger id="txt-newline">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="lf">LF (Unix)</SelectItem>
                    <SelectItem value="crlf">CRLF (Windows)</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="grid gap-2">
                <label htmlFor="txt-page-separator" className="text-sm text-muted">Separador de página</label>
                <Select value={pageSeparator} onValueChange={setPageSeparator}>
                  <SelectTrigger id="txt-page-separator">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="form_feed">Quebra de página (form feed)</SelectItem>
                    <SelectItem value="blank_line">Linha em branco</SelectItem>
                    <SelectItem value="marker">Marcador [página N]</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </>
          ) : (
            <div className="grid gap-2">
              <label htmlFor="csv-profile" className="text-sm text-muted">Perfil CSV</label>
              <Select value={csvProfile} onValueChange={setCsvProfile}>
                <SelectTrigger id="csv-profile">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="interoperable">Interoperável (vírgula, UTF-8)</SelectItem>
                  <SelectItem value="excel_br">Excel Brasil (ponto e vírgula, BOM)</SelectItem>
                </SelectContent>
              </Select>
            </div>
          )}
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancelar
          </Button>
          <Button onClick={apply}>Gerar</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
