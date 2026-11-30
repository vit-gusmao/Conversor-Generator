import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { listConversationDocuments, replaceConversationDocuments } from '@/services/assistant';

export function useConversationDocuments(id: string | null) {
  const client = useQueryClient();
  const query = useQuery({ queryKey: ['assistant', 'documents', id], queryFn: () => listConversationDocuments(id as string), enabled: Boolean(id) });
  const mutation = useMutation({ mutationFn: (ids: string[]) => replaceConversationDocuments(id as string, ids), onSuccess: (data) => client.setQueryData(['assistant', 'documents', id], data) });
  return { ...query, replace: mutation.mutateAsync, saving: mutation.isPending };
}
