import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { FeatureGate } from '@/components/layout/feature-gate';

vi.mock('@/hooks/use-capabilities', () => ({
  useCapabilities: () => ({
    data: { features: { assistant: false } },
    isPending: false,
    isError: false,
  }),
}));

describe('FeatureGate', () => {
  it('explains an unavailable feature and makes its controls inert', () => {
    render(
      <FeatureGate feature="assistant" label="Assistente">
        <button>Enviar mensagem</button>
      </FeatureGate>,
    );
    expect(screen.getByText(/recurso indisponível: assistente/i)).toBeInTheDocument();
    expect(screen.getByRole('group')).toHaveAttribute('inert');
  });
});
