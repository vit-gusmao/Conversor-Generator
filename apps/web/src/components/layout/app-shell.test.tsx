import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AppShell } from '@/components/layout/app-shell';

describe('AppShell mobile navigation', () => {
  it('opens a mobile menu with route-aware navigation links', () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/conversions/conv-1']}>
          <AppShell />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: /abrir navegação/i }));
    expect(screen.getByRole('dialog', { name: /navegação principal/i })).toBeInTheDocument();
    const dialog = screen.getByRole('dialog', { name: /navegação principal/i });
    expect(within(dialog).getByRole('link', { name: /converter/i })).toHaveAttribute('aria-current', 'page');
  });
});
