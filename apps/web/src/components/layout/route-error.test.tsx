import { afterEach, describe, expect, it, vi } from 'vitest';
import { createMemoryRouter, RouterProvider, Link, Outlet } from 'react-router-dom';
import { render, screen } from '@testing-library/react';

import { RouteError } from '@/components/layout/route-error';
import {
  clearChunkReloadFlag,
  handleChunkFailure,
  lazyWithReload,
} from '@/lib/lazy-with-reload';

function Boom(): never {
  throw new Error('explodiu');
}

function Shell() {
  return (
    <div>
      <nav data-testid="shell-nav">
        <Link to="/history">Histórico</Link>
      </nav>
      <Outlet />
    </div>
  );
}

afterEach(() => {
  clearChunkReloadFlag();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('RouteError — shell resiliente (P6-A6/D4)', () => {
  it('um erro de render numa rota filha mantém a navegação visível', () => {
    const router = createMemoryRouter(
      [
        {
          path: '/',
          element: <Shell />,
          children: [
            { path: 'conversions/:id/result', errorElement: <RouteError />, element: <Boom /> },
          ],
        },
      ],
      { initialEntries: ['/conversions/conv-1/result'] },
    );

    render(<RouterProvider router={router} />);

    expect(screen.getByTestId('shell-nav')).toBeInTheDocument();
    expect(screen.getByText(/algo deu errado nesta página/i)).toBeInTheDocument();
    expect(screen.getByText(/explodiu/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /recarregar/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /voltar ao início/i })).toBeInTheDocument();
  });

  it('handleChunkFailure recarrega uma vez em falha de chunk e não entra em loop', () => {
    const reload = vi.fn();
    vi.stubGlobal('location', { ...window.location, reload } as unknown as Location);

    const chunkError = new Error('Failed to fetch dynamically imported module');
    expect(handleChunkFailure(chunkError)).toBe(true);
    expect(window.sessionStorage.getItem('web:chunk-reload')).toBe('1');

    // Second failure with the flag set: no reload loop.
    expect(handleChunkFailure(chunkError)).toBe(false);

    // A common error never reloads.
    clearChunkReloadFlag();
    expect(handleChunkFailure(new Error('render bug'))).toBe(false);
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('lazyWithReload delega a decisão de reload e repropaga o erro', async () => {
    const reload = vi.fn();
    vi.stubGlobal('location', { ...window.location, reload } as unknown as Location);

    const failing = vi.fn(async () => {
      throw new Error('Failed to fetch dynamically imported module');
    });
    const Component = lazyWithReload(failing);

    const router = createMemoryRouter(
      [{ path: '/', element: <Component />, errorElement: <RouteError /> }],
      { initialEntries: ['/'] },
    );
    render(<RouterProvider router={router} />);
    await vi.waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
    expect(window.sessionStorage.getItem('web:chunk-reload')).toBe('1');
    expect(await screen.findByText(/algo deu errado nesta página/i)).toBeInTheDocument();
  });
});
