import { useState } from 'react';
import { ChevronDown, ChevronUp } from 'lucide-react';
import type { ConversionOptionsV2, ConversionOptionsV3, CsvProfile, NewlineMode, OutputFormat, PageSeparator } from '@pdf2x/contracts';
import { Button } from '@/components/ui/button';

const FORMATS: Array<{ value: OutputFormat; label: string }> = [
  { value: 'xlsx', label: 'Excel completo (.xlsx)' },
  { value: 'txt', label: 'Texto (.txt)' },
  { value: 'csv', label: 'Tabelas (.csv)' },
  { value: 'fields_xlsx', label: 'Planilha de campos (.xlsx)' },
  { value: 'fields_csv', label: 'Campos (.csv)' },
];

export function ConversionOptionsPanel({
  value,
  onChange,
  spreadsheetValue,
  onSpreadsheetChange,
  disabled = false,
}: {
  value: ConversionOptionsV2;
  onChange: (value: ConversionOptionsV2) => void;
  spreadsheetValue: ConversionOptionsV3;
  onSpreadsheetChange: (value: ConversionOptionsV3) => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const updateFormats = (format: OutputFormat, checked: boolean) => {
    const formats = checked
      ? Array.from(new Set([...value.target_formats, format]))
      : value.target_formats.filter((item) => item !== format);
    if (formats.length === 0) return;
    onChange({ ...value, target_formats: formats });
  };

  return (
    <section className="rounded-xl border border-border bg-surface/50 p-3 text-left">
      <Button
        type="button"
        variant="ghost"
        className="w-full justify-between"
        aria-expanded={open}
        aria-label="Opções de conversão"
        onClick={() => setOpen((current) => !current)}
      >
        Opções de conversão
        {open ? <ChevronUp aria-hidden="true" /> : <ChevronDown aria-hidden="true" />}
      </Button>
      {open ? (
        <div className="mt-3 grid gap-4 sm:grid-cols-2" aria-label="Configurações de conversão">
          <fieldset disabled={disabled} className="space-y-2">
            <legend className="text-sm font-medium">Formatos de saída</legend>
            {FORMATS.map((format) => (
              <label key={format.value} className="flex items-center gap-2 text-sm text-muted">
                <input
                  type="checkbox"
                  aria-label={format.label}
                  checked={value.target_formats.includes(format.value)}
                  onChange={(event) => updateFormats(format.value, event.target.checked)}
                />
                {format.label}
              </label>
            ))}
          </fieldset>
          <div className="space-y-3">
            <label className="block space-y-1 text-sm">
              <span>Quebra de linha</span>
              <select
                aria-label="Quebra de linha"
                disabled={disabled}
                className="w-full rounded-lg border border-border bg-surface-2 px-3 py-2"
                value={value.text.newline}
                onChange={(event) => onChange({ ...value, text: { ...value.text, newline: event.target.value as NewlineMode } })}
              >
                <option value="lf">LF</option>
                <option value="crlf">CRLF</option>
              </select>
            </label>
            <label className="block space-y-1 text-sm">
              <span>Separador de página</span>
              <select
                aria-label="Separador de página"
                disabled={disabled}
                className="w-full rounded-lg border border-border bg-surface-2 px-3 py-2"
                value={value.text.page_separator}
                onChange={(event) => onChange({ ...value, text: { ...value.text, page_separator: event.target.value as PageSeparator } })}
              >
                <option value="form_feed">Quebra de formulário</option>
                <option value="marker">Marcador de página</option>
                <option value="none">Nenhum</option>
              </select>
            </label>
            <label className="block space-y-1 text-sm">
              <span>Perfil CSV</span>
              <select
                aria-label="Perfil CSV"
                disabled={disabled}
                className="w-full rounded-lg border border-border bg-surface-2 px-3 py-2"
                value={value.csv.profile}
                onChange={(event) => onChange({ ...value, csv: { ...value.csv, profile: event.target.value as CsvProfile } })}
              >
                <option value="excel_br">Excel Brasil</option>
                <option value="interoperable">Interoperável</option>
              </select>
            </label>
            <label className="block space-y-1 text-sm">
              <span>Delimitador CSV</span>
              <select
                aria-label="Delimitador CSV"
                disabled={disabled}
                className="w-full rounded-lg border border-border bg-surface-2 px-3 py-2"
                value={value.csv.delimiter ?? ''}
                onChange={(event) => onChange({ ...value, csv: { ...value.csv, delimiter: event.target.value || null } })}
              >
                <option value="">Automático pelo perfil</option>
                <option value=",">Vírgula</option>
                <option value=";">Ponto e vírgula</option>
                <option value="\t">Tabulação</option>
              </select>
            </label>
          </div>
          <div className="space-y-3 sm:col-span-2">
            <h3 className="text-sm font-medium">Entrada de planilhas</h3>
            <label className="block space-y-1 text-sm">
              <span>Abas (separadas por vírgula; vazio lê todas)</span>
              <input
                aria-label="Abas da planilha"
                disabled={disabled}
                className="w-full rounded-lg border border-border bg-surface-2 px-3 py-2"
                value={spreadsheetValue.spreadsheet.sheet_names?.join(', ') ?? ''}
                onChange={(event) => onSpreadsheetChange({
                  ...spreadsheetValue,
                  spreadsheet: {
                    ...spreadsheetValue.spreadsheet,
                    sheet_names: event.target.value.trim()
                      ? event.target.value.split(',').map((name) => name.trim()).filter(Boolean)
                      : null,
                  },
                })}
              />
            </label>
            <label className="block space-y-1 text-sm">
              <span>Linha de cabeçalho</span>
              <select
                aria-label="Linha de cabeçalho"
                disabled={disabled}
                className="w-full rounded-lg border border-border bg-surface-2 px-3 py-2"
                value={spreadsheetValue.spreadsheet.header_row === null ? 'auto' : spreadsheetValue.spreadsheet.header_row ? 'yes' : 'no'}
                onChange={(event) => onSpreadsheetChange({
                  ...spreadsheetValue,
                  spreadsheet: {
                    ...spreadsheetValue.spreadsheet,
                    header_row: event.target.value === 'auto' ? null : event.target.value === 'yes',
                  },
                })}
              >
                <option value="auto">Detectar automaticamente</option>
                <option value="yes">Primeira linha é cabeçalho</option>
                <option value="no">Primeira linha é dado</option>
              </select>
            </label>
            <label className="block space-y-1 text-sm">
              <span>Codificação CSV</span>
              <select
                aria-label="Codificação CSV"
                disabled={disabled}
                className="w-full rounded-lg border border-border bg-surface-2 px-3 py-2"
                value={spreadsheetValue.spreadsheet.csv_encoding ?? ''}
                onChange={(event) => onSpreadsheetChange({
                  ...spreadsheetValue,
                  spreadsheet: { ...spreadsheetValue.spreadsheet, csv_encoding: event.target.value || null },
                })}
              >
                <option value="">Detectar UTF-8</option>
                <option value="utf-8">UTF-8</option>
                <option value="utf-8-sig">UTF-8 com BOM</option>
                <option value="cp1252">Windows-1252</option>
                <option value="iso-8859-1">ISO-8859-1</option>
              </select>
            </label>
          </div>
        </div>
      ) : null}
      <p className="mt-2 text-xs text-muted-2">O OCR necessário para ler documentos não pode ser desativado.</p>
    </section>
  );
}
