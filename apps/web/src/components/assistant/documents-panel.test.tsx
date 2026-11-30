import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { DocumentsPanel } from './documents-panel';

const replace = vi.fn();
vi.mock('@/hooks/use-conversation-documents', () => ({ useConversationDocuments: () => ({ data: { items: [] }, replace, saving: false }) }));
vi.mock('@/hooks/use-conversions', () => ({ useConversions: (filters: { page: number }) => ({ data: { items: [{ conversion_id: `c${filters.page}`, filename: `doc${filters.page}.pdf`, status: 'completed' }], total: 11, page: filters.page, page_size: 10 } }) }));

describe('DocumentsPanel', () => {
  it('supports multi-selection and real page navigation', () => {
    replace.mockClear(); render(<DocumentsPanel conversationId="chat-1" />);
    fireEvent.click(screen.getByRole('checkbox'));
    expect(replace).toHaveBeenCalledWith(['c1']);
    fireEvent.click(screen.getByRole('button', { name: 'Próxima' }));
    expect(screen.getByText('doc2.pdf')).toBeInTheDocument();
    expect(screen.getByText('Página 2 · 11 documentos')).toBeInTheDocument();
  });
});
