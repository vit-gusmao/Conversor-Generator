import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { MessageBubble } from './message-bubble';

describe('MessageBubble', () => {
  it('turns the original citation marker into a page link', () => {
    render(<MemoryRouter><MessageBubble message={{ role: 'assistant', content: 'Veja [D1 p.3].', citations: [{ marker: '[D1 p.3]', conversion_id: 'conv 1', page_number: 3, document_name: 'Contrato', excerpt: 'trecho' }] }} /></MemoryRouter>);
    expect(screen.getByRole('link', { name: '[D1 p.3]' })).toHaveAttribute('href', '/conversions/conv%201/result?page=3');
  });
  it('shows the attached filenames in the user message', () => {
    render(<MemoryRouter><MessageBubble message={{ role: 'user', content: 'Leia este arquivo', citations: [], attachments: [{ attachment_id: 'a1', filename: 'contrato.pdf', mime_type: 'application/pdf', size_bytes: 10, kind: 'pdf', status: 'ready', conversion_id: 'c1', error_code: null }] }} /></MemoryRouter>);
    expect(screen.getByText(/contrato.pdf/)).toBeInTheDocument();
  });
});
