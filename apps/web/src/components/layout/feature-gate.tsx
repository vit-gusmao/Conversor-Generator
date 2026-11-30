import type { ReactNode } from 'react';
import { Alert } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { useCapabilities } from '@/hooks/use-capabilities';

export type FeatureName = 'source_imports' | 'spreadsheet_input' | 'automation_executor' | 'assistant';

const CAPABILITY_LABELS: Record<FeatureName, string> = {
  source_imports: 'importação de fontes',
  spreadsheet_input: 'entrada de planilhas',
  automation_executor: 'execução de automações',
  assistant: 'assistente',
};

export function FeatureGate({
  feature,
  label,
  children,
}: {
  feature: FeatureName;
  label?: string;
  children: ReactNode;
}) {
  const capabilities = useCapabilities();
  const enabled = feature === 'assistant'
    ? capabilities.data?.assistant?.enabled === true
    : capabilities.data?.features?.[feature] === true;
  const unavailable = capabilities.isError || (!capabilities.isPending && !enabled);

  return (
    <div role="group" aria-disabled={unavailable} inert={unavailable || undefined}>
      {unavailable ? (
        <Alert variant="warning" className="mb-3" title={`Recurso indisponível: ${label ?? CAPABILITY_LABELS[feature]}`}>
          {capabilities.isError
            ? <span className="flex flex-wrap items-center justify-between gap-3"><span>Não foi possível confirmar este recurso com a API.</span><Button variant="secondary" size="sm" onClick={() => void capabilities.refetch()}>Tentar novamente</Button></span>
            : 'O runtime atual não habilitou este recurso. Peça ao operador para ativá-lo na configuração do serviço.'}
        </Alert>
      ) : null}
      {children}
    </div>
  );
}
