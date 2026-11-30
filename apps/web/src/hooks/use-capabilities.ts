import { useQuery } from '@tanstack/react-query';
import { getCapabilities } from '@/services/conversions';
import type { Capabilities } from '@/services/conversions';

export function useCapabilities() {
  return useQuery<Capabilities>({
    queryKey: ['capabilities'],
    queryFn: getCapabilities,
    staleTime: 5 * 60_000,
    retry: 1,
  });
}
