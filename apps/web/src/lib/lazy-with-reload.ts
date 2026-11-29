import { lazy } from 'react';

const RELOAD_FLAG = 'web:chunk-reload';

function isChunkLoadFailure(error: unknown): boolean {
  const message = error instanceof Error ? error.message : String(error);
  // Chrome/Edge, Firefox and Safari phrase the same failure differently.
  return /failed to fetch dynamically imported module/i.test(message)
    || /importing a module script failed/i.test(message)
    || /error loading dynamically imported module/i.test(message);
}

/**
 * One-shot reload decision for a failed lazy chunk (P6-A6/D4). Returns true
 * when a reload was triggered: the first chunk failure reloads once (flag in
 * sessionStorage, so loops are impossible); a second failure — or a common
 * error — is left for the route error boundary.
 */
export function handleChunkFailure(error: unknown): boolean {
  if (!isChunkLoadFailure(error)) return false;
  if (window.sessionStorage.getItem(RELOAD_FLAG)) return false;
  window.sessionStorage.setItem(RELOAD_FLAG, '1');
  window.location.reload();
  return true;
}

/**
 * Route-level code splitting that survives a stale deployment (P6-A6/D4).
 *
 * After a redeploy the old HTML references hashed chunks that no longer
 * exist; the first navigation to that route fails to fetch the module. The
 * page reloads ONCE and the fresh HTML loads the fresh chunks. A second
 * failure is a real error and reaches the route error boundary.
 */
export function lazyWithReload<T extends { default: React.ComponentType<Record<string, unknown>> }>(
  factory: () => Promise<T>,
): React.LazyExoticComponent<React.ComponentType<Record<string, unknown>>> {
  return lazy(async () => {
    try {
      return await factory();
    } catch (error) {
      handleChunkFailure(error);
      throw error;
    }
  });
}

/** Test/UX helper: clears the once-only reload flag. */
export function clearChunkReloadFlag(): void {
  window.sessionStorage.removeItem(RELOAD_FLAG);
}
