import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { BundleListResponse, BundleSummary, CreateBundleRequest } from '@pdf2x/contracts';
import { deleteBundle, createBundle, getBundle, listBundles } from '@/services/bundles';

export const bundleQueryKeys = {
  root: ['bundles'] as const,
  list: (batchId?: string) => ['bundles', 'list', batchId ?? null] as const,
  detail: (id: string) => ['bundles', 'detail', id] as const,
};

const isActive = (status: BundleSummary['status']) => status === 'queued' || status === 'running';

export function useBundles(batchId?: string) {
  return useQuery<BundleListResponse>({
    queryKey: bundleQueryKeys.list(batchId),
    queryFn: () => listBundles({ batch_id: batchId, limit: 50 }),
    refetchInterval: (query) => query.state.data?.items.some((bundle) => isActive(bundle.status)) ? 1500 : false,
    retry: 1,
  });
}

export function useBundle(id: string | null | undefined) {
  return useQuery<BundleSummary>({
    queryKey: bundleQueryKeys.detail(id ?? ''),
    queryFn: () => getBundle(id as string),
    enabled: Boolean(id),
    refetchInterval: (query) => query.state.data && isActive(query.state.data.status) ? 1500 : false,
    retry: 1,
  });
}

export function useCreateBundle() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (request: CreateBundleRequest) => createBundle(request),
    onSuccess: (bundle) => {
      client.setQueryData(bundleQueryKeys.detail(bundle.bundle_id), bundle);
      void client.invalidateQueries({ queryKey: bundleQueryKeys.root });
    },
  });
}

export function useDeleteBundle() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => deleteBundle(id),
    onSuccess: () => { void client.invalidateQueries({ queryKey: bundleQueryKeys.root }); },
  });
}
