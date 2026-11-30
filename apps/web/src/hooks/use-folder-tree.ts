import { useQuery } from '@tanstack/react-query';
import { listFolderTree } from '@/services/sources';

export function useFolderTree(rootId: string | null, path = '') {
  return useQuery({
    queryKey: ['source-roots', rootId ?? 'none', 'tree', path],
    queryFn: () => listFolderTree(rootId as string, path),
    enabled: Boolean(rootId),
    staleTime: 10_000,
  });
}
