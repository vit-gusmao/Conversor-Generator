import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { getAutomationSettings, updateAutomationSettings } from '@/services/automation';

export const automationSettingsKey = ['automations', 'settings'] as const;

export function useAutomationSettings() {
  return useQuery({ queryKey: automationSettingsKey, queryFn: getAutomationSettings, staleTime: 5_000 });
}

export function useSetAutomationPaused() {
  const client = useQueryClient();
  return useMutation({ mutationFn: updateAutomationSettings, onSuccess: (settings) => client.setQueryData(automationSettingsKey, settings) });
}
