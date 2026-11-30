import { useQuery } from '@tanstack/react-query';
import { getAssistantStatus } from '@/services/assistant';

export function useAssistantStatus() {
  return useQuery({ queryKey: ['assistant', 'status'], queryFn: getAssistantStatus, staleTime: 30_000, refetchInterval: 30_000 });
}
