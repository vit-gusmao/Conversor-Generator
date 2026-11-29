import { fileURLToPath, URL } from 'node:url';
import { defineConfig, loadEnv, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

/**
 * Dev proxy target per mode (P6-A6/D5):
 * - `standalone` (default): the Python engine on http://localhost:8000;
 * - `full`: the NestJS gateway on http://localhost:3000.
 * Both are overridden by VITE_API_PROXY_TARGET.
 */
function proxyTargetFor(mode: string, env: Record<string, string>): string {
  const explicit = env.VITE_API_PROXY_TARGET || process.env.VITE_API_PROXY_TARGET;
  if (explicit) return explicit;
  if (mode === 'full') return 'http://localhost:3000';
  return 'http://localhost:8000';
}

/**
 * Startup probe: if the proxy target does not answer `GET /health`, print a
 * clear warning instead of letting every request fail with a confusing 500.
 */
function backendHealthCheck(target: () => string): Plugin {
  return {
    name: 'backend-health-check',
    configureServer(server) {
      const check = async () => {
        const url = `${target()}/health`;
        try {
          const response = await fetch(url, { signal: AbortSignal.timeout(2000) });
          if (!response.ok) {
            server.config.logger.warn(
              `[dev-proxy] ${url} respondeu ${response.status} — o backend pode não estar pronto.`,
            );
          }
          return;
        } catch {
          server.config.logger.warn(
            `[dev-proxy] Nenhum backend em ${url}. ` +
              'Inicie `starter-local-server.cmd` (standalone) ou `npm run dev:api` (full), ' +
              'ou aponte VITE_API_PROXY_TARGET para outro destino.',
          );
        }
      };
      // Run after the server prints its own banner.
      server.httpServer?.once('listening', () => {
        setTimeout(() => void check(), 300);
      });
    },
  };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const proxyTarget = proxyTargetFor(mode, env);

  return {
    plugins: [react(), tailwindcss(), backendHealthCheck(() => proxyTarget)],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    optimizeDeps: {
      exclude: ['@pdf2x/contracts'],
    },
    server: {
      port: 5173,
      strictPort: false,
      fs: {
        // The contracts package is linked from ../../packages/contracts.
        allow: [fileURLToPath(new URL('.', import.meta.url)), fileURLToPath(new URL('../..', import.meta.url))],
      },
      proxy: {
        '/api': {
          target: proxyTarget,
          changeOrigin: true,
          ws: false,
          // SSE must not be buffered.
          configure: (proxy) => {
            proxy.on('proxyReq', (proxyReq) => {
              proxyReq.setHeader('Accept-Encoding', 'identity');
            });
          },
        },
      },
    },
    build: {
      outDir: 'dist',
      sourcemap: false,
      chunkSizeWarningLimit: 900,
    },
  };
});
