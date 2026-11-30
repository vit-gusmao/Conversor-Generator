import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ModelStatusBadge } from './model-status-badge';

describe('ModelStatusBadge', () => {
  it('shows the OCR wait state from the live chat phase', () => {
    render(<ModelStatusBadge status={{ enabled: true, available: true, model: 'qwen3.5:9b-q4_K_M' }} phase="waiting_model" />);
    expect(screen.getByText('Aguardando OCR')).toBeInTheDocument();
    expect(screen.getByText('qwen3.5:9b-q4_K_M')).toBeInTheDocument();
  });
});
