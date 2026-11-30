import { apiFetch } from '@/lib/api';

export interface KnowledgeCollection {
  collection_id: string;
  name: string;
  description: string | null;
  scope: 'documents' | 'studies' | string;
  chunks: number;
  created_at?: string | null;
}

export async function listCollections(): Promise<{ items: KnowledgeCollection[]; total: number }> {
  return apiFetch<{ items: KnowledgeCollection[]; total: number }>('/knowledge/collections');
}

export async function createCollection(input: {
  name: string;
  description?: string | null;
  scope?: 'documents' | 'studies';
}): Promise<KnowledgeCollection> {
  return apiFetch<KnowledgeCollection>('/knowledge/collections', { method: 'POST', json: input });
}

export async function deleteCollection(id: string): Promise<void> {
  await apiFetch<void>(`/knowledge/collections/${encodeURIComponent(id)}`, { method: 'DELETE' });
}
