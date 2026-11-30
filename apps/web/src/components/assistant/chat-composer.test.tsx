import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ChatComposer } from './chat-composer';

const attachment = (id: string, status: 'ready' | 'converting') => ({ attachment_id: id, filename: `${id}.txt`, mime_type: 'text/plain', size_bytes: 2, kind: 'text' as const, status, conversion_id: null, error_code: null });
const props = (overrides = {}) => ({ value: 'Pergunta', onChange: vi.fn(), attachments: [], onFiles: vi.fn(), onRemove: vi.fn(), onRetry: vi.fn(), onSend: vi.fn(), ...overrides });

describe('ChatComposer', () => {
  it('shows two files dropped as separate chips', () => {
    const onFiles = vi.fn(); render(<ChatComposer {...props({ onFiles })} />);
    const area = screen.getByRole('form', { name: 'Escrever mensagem' });
    const first = new File(['a'], 'a.txt', { type: 'text/plain' }); const second = new File(['b'], 'b.txt', { type: 'text/plain' });
    fireEvent.drop(area, { dataTransfer: { files: [first, second] } });
    expect(onFiles).toHaveBeenCalledWith([first, second]);
  });
  it('blocks sending until every attachment is ready', () => {
    render(<ChatComposer {...props({ attachments: [attachment('a', 'ready'), attachment('b', 'converting')] })} />);
    expect(screen.getByRole('button', { name: 'Enviar' })).toBeDisabled();
  });
  it('offers retry for failed attachments', () => {
    const onRetry = vi.fn(); render(<ChatComposer {...props({ attachments: [{ ...attachment('x', 'ready'), status: 'failed' },], onRetry })} />);
    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo x.txt' }));
    expect(onRetry).toHaveBeenCalledOnce();
  });
  it('removes an attachment chip', () => {
    const onRemove = vi.fn(); render(<ChatComposer {...props({ attachments: [attachment('a', 'ready')], onRemove })} />);
    fireEvent.click(screen.getByRole('button', { name: 'Remover a.txt' }));
    expect(onRemove).toHaveBeenCalledOnce();
  });
  it('shows upload progress', () => {
    render(<ChatComposer {...props({ uploading: true, uploadProgress: 42 })} />);
    expect(screen.getByLabelText('Progresso do envio dos anexos')).toHaveAttribute('value', '42');
    expect(screen.getByText('42%')).toBeInTheDocument();
  });
});
