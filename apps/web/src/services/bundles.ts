import type { BundleListResponse, BundleSummary, CreateBundleRequest } from '@pdf2x/contracts';
import { apiBlob, apiFetch } from '@/lib/api';

const ACTIVE_BUNDLE_IDS = 'pdf2x.active_bundle_ids';

function readActiveIds(): string[] {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(ACTIVE_BUNDLE_IDS) ?? '[]');
    return Array.isArray(value) ? value.filter((id): id is string => typeof id === 'string') : [];
  } catch {
    return [];
  }
}

function writeActiveIds(ids: string[]): void {
  try { sessionStorage.setItem(ACTIVE_BUNDLE_IDS, JSON.stringify([...new Set(ids)])); } catch { /* storage can be disabled */ }
}

export function activeBundleIds(): string[] { return readActiveIds(); }
export function trackBundle(id: string): void { writeActiveIds([...readActiveIds(), id]); }
export function untrackBundle(id: string): void { writeActiveIds(readActiveIds().filter((value) => value !== id)); }

export async function createBundle(request: CreateBundleRequest): Promise<BundleSummary> {
  const key = typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `bundle-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  const bundle = await apiFetch<BundleSummary>('/bundles', {
    method: 'POST', json: request, headers: { 'Idempotency-Key': key },
  });
  trackBundle(bundle.bundle_id);
  return bundle;
}

export async function listBundles(params: { batch_id?: string; limit?: number } = {}): Promise<BundleListResponse> {
  return apiFetch<BundleListResponse>('/bundles', { query: params });
}

export async function getBundle(id: string): Promise<BundleSummary> {
  return apiFetch<BundleSummary>(`/bundles/${encodeURIComponent(id)}`);
}

export async function downloadBundle(id: string): Promise<Blob> {
  return apiBlob(`/bundles/${encodeURIComponent(id)}/download`);
}

export async function deleteBundle(id: string): Promise<void> {
  await apiFetch<unknown>(`/bundles/${encodeURIComponent(id)}`, { method: 'DELETE' });
  untrackBundle(id);
}
