import { Button } from '@/components/ui/button';
import { useAutomationSettings, useSetAutomationPaused } from '@/hooks/use-automations';
import { explainError } from '@/lib/errors';
import { toast } from '@/stores/ui';

export function PauseBanner() {
  const settings = useAutomationSettings();
  const setPaused = useSetAutomationPaused();
  const paused = settings.data?.paused === true;
  return <div role={paused ? 'status' : undefined} className={`flex flex-wrap items-center justify-between gap-3 rounded-lg border p-3 text-sm ${paused ? 'border-warning/50 bg-warning/10' : 'border-border'}`}>
    <span>{paused ? 'Automações pausadas globalmente. Novas ocorrências não serão criadas enquanto a pausa estiver ativa.' : 'Pausa global das automações'}</span>
    <Button size="sm" variant={paused ? 'default' : 'outline'} disabled={setPaused.isPending || settings.isLoading || settings.isError} onClick={() => setPaused.mutate(!paused, { onError: (error) => toast({ title: paused ? 'Falha ao retomar' : 'Falha ao pausar', description: explainError(error), variant: 'error' }) })}>{paused ? 'Retomar' : 'Pausar automações'}</Button>
  </div>;
}
