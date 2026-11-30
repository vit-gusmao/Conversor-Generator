import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { PageHeader } from '@/components/layout/page-header';
import { FolderTree } from '@/components/automation/folder-tree';
import { useCreateSource, useSourceRoots, useValidateSource } from '@/hooks/use-sources';
import { useCreateSchedule } from '@/hooks/use-schedules';
import { pickSource, isDesktopRuntime } from '@/lib/platform';
import { toast } from '@/stores/ui';
import type { ScheduleCreateRequest } from '@pdf2x/contracts';

const steps = ['Pasta', 'Filtros', 'Saída', 'Quando'] as const;

export function AutomationWizardPage() {
  const navigate = useNavigate();
  const roots = useSourceRoots();
  const createSource = useCreateSource();
  const createSchedule = useCreateSchedule();
  const validateSource = useValidateSource();
  const [step, setStep] = useState(0);
  const [rootId, setRootId] = useState('');
  const [path, setPath] = useState('');
  const [name, setName] = useState('');
  const [sourceId, setSourceId] = useState<string | null>(null);
  const [include, setInclude] = useState('*.pdf');
  const [exclude, setExclude] = useState('~$*,*.tmp,~wrd*');
  const [recursive, setRecursive] = useState(true);
  const [formats, setFormats] = useState<string[]>(['fields_xlsx']);
  const [consolidatedEnabled, setConsolidatedEnabled] = useState(false);
  const [consolidatedFormat, setConsolidatedFormat] = useState<'xlsx' | 'csv'>('xlsx');
  const [folderOutput, setFolderOutput] = useState(false);
  const [outputRoot, setOutputRoot] = useState('');
  const [conflict, setConflict] = useState<'suffix'|'overwrite_generated'|'skip'>('suffix');
  const [preview, setPreview] = useState<{ total_files?: number; estimated_files: number; total_bytes?: number; estimated_bytes: number; truncated?: boolean } | null>(null);
  const [frequency, setFrequency] = useState<'daily'|'weekly'|'monthly'|'interval'|'once'>('daily');
  const [time, setTime] = useState('08:00');
  const [timezone, setTimezone] = useState(Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC');
  const [days, setDays] = useState<string[]>(['mon','wed','fri']);
  const [scheduleName, setScheduleName] = useState('');
  const [error, setError] = useState('');
  const desktop = isDesktopRuntime();
  const availableRoots = (roots.data ?? []).filter((root) => root.runtime_available);

  const next = async () => {
    setError('');
    if (step === 0 && (!rootId || !name.trim())) return setError('Escolha uma raiz autorizada e informe o nome da automação.');
    if (step === 1 && !include.trim()) return setError('Informe ao menos um padrão de arquivo.');
    if (step === 1 && !preview) {
      try {
        let selectedSourceId = sourceId;
        if (!selectedSourceId) {
          const source = await createSource.mutateAsync({ root_id: rootId, relative_path: path, kind: 'directory', name: name.trim(), recursive, include_patterns: include.split(',').map((s) => s.trim()).filter(Boolean), exclude_patterns: exclude.split(',').map((s) => s.trim()).filter(Boolean) });
          selectedSourceId = source.id;
          setSourceId(source.id);
        }
        const result = await validateSource.mutateAsync(selectedSourceId);
        if (!result.ok) return setError(result.message ?? 'A fonte não está disponível para validação.');
        setPreview(result);
      } catch (cause) { return setError(cause instanceof Error ? cause.message : 'Falha na prévia da pasta.'); }
    }
    if (step === 2 && formats.length === 0) return setError('Escolha ao menos um formato de saída.');
    setStep(Math.min(step + 1, 3));
  };

  const finish = async () => {
    setError('');
    try {
      let selectedSourceId = sourceId;
      if (!selectedSourceId) {
        const source = await createSource.mutateAsync({ root_id: rootId, relative_path: path, kind: 'directory', name: name.trim(), recursive, include_patterns: include.split(',').map((s) => s.trim()).filter(Boolean), exclude_patterns: exclude.split(',').map((s) => s.trim()).filter(Boolean) });
        selectedSourceId = source.id;
        setSourceId(source.id);
      }
      const rule = frequency === 'daily' ? { kind: 'daily', times: [time] }
        : frequency === 'weekly' ? { kind: 'weekly', days, times: [time] }
        : frequency === 'monthly' ? { kind: 'monthly', days_of_month: [1], times: [time] }
        : frequency === 'once' ? { kind: 'once', at_local: `${new Date().toISOString().slice(0,10)}T${time}` }
        : { kind: 'interval', every: 1, unit: 'hours', anchor_at: new Date().toISOString() };
      const outputs = { formats, consolidated: { enabled: consolidatedEnabled, format: consolidatedFormat, filename_template: '{automacao}_{data}' }, write_to_folder: { enabled: folderOutput, root_id: folderOutput ? outputRoot : null, relative_path: '', mirror_subfolders: true, conflict }, collection_id: null };
      const schedule = await createSchedule.mutateAsync({ name: scheduleName.trim() || name.trim(), source_id: selectedSourceId, rule, timezone, misfire_policy: 'run_once_latest', overlap_policy: 'skip', options: { schema_version: 3 }, index_collection_id: null, outputs } as unknown as ScheduleCreateRequest);
      toast({ title: 'Automação criada', variant: 'success' });
      navigate(`/schedules/${schedule.id}`);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Não foi possível salvar a automação.'); }
  };

  return <div className="space-y-6">
    <PageHeader title="Nova automação de pasta" description="Configure a pasta, os filtros, os resultados e o gatilho em quatro passos." backTo={{ to: '/automations', label: 'Automações' }} />
    <ol className="grid grid-cols-4 gap-2" aria-label="Passos da automação">{steps.map((label, index) => <li key={label} aria-current={index === step ? 'step' : undefined} className={`rounded border p-2 text-center text-sm ${index === step ? 'border-accent text-foreground' : 'border-border text-muted'}`}>{index + 1}. {label}</li>)}</ol>
    <Card><CardHeader><CardTitle>{steps[step]}</CardTitle></CardHeader><CardContent className="space-y-4">
      {step === 0 ? <>
        <label className="block text-sm">Nome da automação<Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Documentos financeiros" /></label>
        <label className="block text-sm">Raiz autorizada<select className="mt-1 w-full rounded border bg-background p-2" value={rootId} onChange={(e) => setRootId(e.target.value)}><option value="">Escolha uma raiz</option>{availableRoots.map((root) => <option key={root.id} value={root.id}>{root.label ?? root.id}</option>)}</select></label>
        {desktop ? <Button variant="outline" onClick={async () => { const selection = await pickSource('directory'); if (selection) { setRootId(selection.root_id); setPath(selection.display_path); setName((selection.display_path.split(/[\\/]/).filter(Boolean).pop()) || 'Automação de pasta'); void roots.refetch(); } }}>Escolher pasta…</Button> : null}
        {!desktop && rootId ? <FolderTree rootId={rootId} onSelect={setPath} /> : null}
        <p className="text-xs text-muted">Site: selecione somente pastas dentro de uma raiz autorizada; caminhos do computador não são aceitos.</p>
      </> : null}
      {step === 1 ? <>
        <label className="block text-sm">Incluir padrões separados por vírgula<Input value={include} onChange={(e) => setInclude(e.target.value)} /></label><label className="block text-sm">Excluir padrões<Input value={exclude} onChange={(e) => setExclude(e.target.value)} /></label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={recursive} onChange={(e) => setRecursive(e.target.checked)} /> Incluir subpastas</label><p className="text-sm text-muted">Os padrões iniciais selecionam PDFs e ignoram arquivos temporários.</p>
        {preview ? <div role="status" className="rounded bg-surface-2 p-3 text-sm">Prévia: {preview.total_files ?? preview.estimated_files} arquivo(s) PDF · {preview.total_bytes ?? preview.estimated_bytes} bytes{preview.truncated ? ' · contagem limitada' : ''}</div> : null}
      </> : null}
      {step === 2 ? <>
        <fieldset className="space-y-2"><legend className="text-sm font-medium">Formatos por arquivo</legend>{[['txt','TXT'],['fields_xlsx','Planilha de campos .xlsx'],['fields_csv','Campos .csv'],['xlsx','Excel completo']].map(([key,label]) => <label key={key} className="flex items-center gap-2 text-sm"><input type="checkbox" checked={formats.includes(key)} onChange={(e) => setFormats((old) => e.target.checked ? [...old,key] : old.filter((x) => x !== key))} /> {label}</label>)}</fieldset>
        <fieldset className="space-y-2 rounded border border-border p-3">
          <label className="flex items-center gap-2 text-sm font-medium">
            <input type="checkbox" checked={consolidatedEnabled} onChange={(event) => setConsolidatedEnabled(event.target.checked)} />
            Gerar um único Excel com todos os PDFs desta execução
          </label>
          {consolidatedEnabled ? <div className="space-y-2 pl-6">
            <label className="block text-sm">Formato do arquivo único
              <select className="mt-1 w-full rounded border bg-background p-2" value={consolidatedFormat} onChange={(event) => setConsolidatedFormat(event.target.value as 'xlsx' | 'csv')}>
                <option value="xlsx">Excel (.xlsx)</option>
                <option value="csv">CSV (.csv)</option>
              </select>
            </label>
            <p className="text-xs text-muted">Cada PDF continua com seus próprios arquivos; o consolidado é um arquivo adicional.</p>
          </div> : null}
        </fieldset>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={folderOutput} onChange={(e) => setFolderOutput(e.target.checked)} /> Gravar resultados numa pasta concedida para escrita</label>
        {folderOutput ? <select className="w-full rounded border bg-background p-2" value={outputRoot} onChange={(e) => setOutputRoot(e.target.value)}><option value="">Raiz de saída autorizada</option>{availableRoots.filter((r) => r.access === 'write').map((root) => <option key={root.id} value={root.id}>{root.label ?? root.id}</option>)}</select> : null}
        {folderOutput ? <label className="block text-sm">Conflito de arquivo<select className="mt-1 w-full rounded border bg-background p-2" value={conflict} onChange={(e) => setConflict(e.target.value as typeof conflict)}><option value="suffix">Criar outro nome (2)</option><option value="overwrite_generated">Sobrescrever apenas arquivo gerado pela automação</option><option value="skip">Ignorar conflito</option></select></label> : null}
      </> : null}
      {step === 3 ? <>
        <label className="block text-sm">Nome do agendamento<Input value={scheduleName} onChange={(e) => setScheduleName(e.target.value)} placeholder={name} /></label>
        <label className="block text-sm">Frequência<select className="mt-1 w-full rounded border bg-background p-2" value={frequency} onChange={(e) => setFrequency(e.target.value as typeof frequency)}>{[['once','Uma vez'],['daily','Diário'],['weekly','Semanal'],['monthly','Mensal'],['interval','Intervalo']].map(([v,l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <label className="block text-sm">Horário local<Input type="time" value={time} onChange={(e) => setTime(e.target.value)} /></label>
        {frequency === 'weekly' ? <fieldset className="flex flex-wrap gap-3">{[['mon','Seg'],['tue','Ter'],['wed','Qua'],['thu','Qui'],['fri','Sex'],['sat','Sáb'],['sun','Dom']].map(([v,l]) => <label key={v} className="flex gap-1"><input type="checkbox" checked={days.includes(v)} onChange={(e) => setDays((old) => e.target.checked ? [...old,v] : old.filter((d) => d !== v))} />{l}</label>)}</fieldset> : null}
        <label className="block text-sm">Fuso IANA<Input value={timezone} onChange={(e) => setTimezone(e.target.value)} list="iana-zones" /><datalist id="iana-zones"><option value="America/Sao_Paulo"/><option value="America/New_York"/><option value="UTC"/></datalist></label>
        <p className="text-xs text-muted">Política padrão: recuperar a ocorrência mais recente após uma pausa e ignorar sobreposições.</p>
      </> : null}
      {error ? <p role="alert" className="text-sm text-danger">{error}</p> : null}
      <div className="flex justify-between"><Button variant="outline" disabled={step === 0} onClick={() => setStep((s) => Math.max(0,s-1))}>Voltar</Button><div className="flex gap-2">{step < 3 ? <Button onClick={() => void next()}>Próximo</Button> : <Button disabled={createSource.isPending || createSchedule.isPending || (folderOutput && !outputRoot)} onClick={() => void finish()}>Criar automação</Button>}<Button asChild variant="ghost"><Link to="/automations">Cancelar</Link></Button></div></div>
    </CardContent></Card>
  </div>;
}
