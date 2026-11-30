import { Badge } from '@/components/ui/badge';
import type { AssistantStatus } from '@/services/assistant';

export function ModelStatusBadge({ status, phase }: { status: AssistantStatus | null; phase?: string | null }) {
  const waiting = phase === 'waiting_model'; const loading = phase === 'loading_model';
  const ready = Boolean(status?.enabled && status.available);
  const label = waiting ? 'Aguardando OCR' : loading ? 'Carregando' : ready ? (status?.loaded ? 'Pronto' : 'Disponível') : status?.enabled ? 'Indisponível' : 'Desativado';
  return <span className="inline-flex items-center gap-2"><Badge variant={ready ? 'success' : 'warning'}>{label}</Badge>{status?.model && <span className="text-xs text-muted-2">{status.model}</span>}{status?.enabled && !status.available && <code className="text-[10px]">ollama pull {status.model}</code>}</span>;
}
