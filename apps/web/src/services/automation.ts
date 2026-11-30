import type { AutomationSettings } from '@pdf2x/contracts';
import { apiFetch } from '@/lib/api';

export function getAutomationSettings(): Promise<AutomationSettings> {
  return apiFetch<AutomationSettings>('/automation/settings');
}

export function updateAutomationSettings(paused: boolean): Promise<AutomationSettings> {
  return apiFetch<AutomationSettings>('/automation/settings', { method: 'PUT', json: { paused } });
}
