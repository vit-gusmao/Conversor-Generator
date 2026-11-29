import { isRouteErrorResponse, useRouteError, Link } from 'react-router-dom';

import { Button } from '@/components/ui/button';
import { clearChunkReloadFlag } from '@/lib/lazy-with-reload';

/**
 * Error boundary of every child route (P6-A6/D4). It renders INSIDE the
 * shell, so the navigation stays visible and usable when a page blows up —
 * the whole app no longer goes down with one screen.
 */
export function RouteError() {
  const error = useRouteError();
  const message = isRouteErrorResponse(error)
    ? `${error.status} ${error.statusText}`
    : error instanceof Error
      ? error.message
      : 'Erro inesperado ao renderizar a página.';

  return (
    <div className="mx-auto flex max-w-lg flex-col items-center gap-4 py-20 text-center">
      <p className="text-xs font-semibold uppercase tracking-widest text-danger">Falha na rota</p>
      <h1 className="text-2xl font-semibold text-foreground">Algo deu errado nesta página</h1>
      <p className="text-sm text-muted">{message}</p>
      <div className="flex flex-wrap items-center justify-center gap-2">
        <Button onClick={() => window.location.reload()}>Recarregar</Button>
        <Button asChild variant="secondary">
          <Link
            to="/"
            onClick={() => clearChunkReloadFlag()}
          >
            Voltar ao início
          </Link>
        </Button>
      </div>
    </div>
  );
}
