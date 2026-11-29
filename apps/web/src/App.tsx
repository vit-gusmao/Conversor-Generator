import {
  RouterProvider,
  createBrowserRouter,
} from 'react-router-dom';
import { AppShell } from '@/components/layout/app-shell';
import { RouteError } from '@/components/layout/route-error';
import { lazyWithReload } from '@/lib/lazy-with-reload';
import { HomePage } from '@/pages/home-page';
import { NotFoundPage } from '@/pages/not-found-page';

// Route-level code splitting: the audit trail is heavy and only needed on
// demand. `lazyWithReload` recovers from a stale deployment's missing chunk
// with a single reload (P6-A6/D4).
const ConversionPage = lazyWithReload(() =>
  import('@/pages/conversion-page').then((module) => ({ default: module.ConversionPage })),
);
const ResultPage = lazyWithReload(() =>
  import('@/pages/result-page').then((module) => ({ default: module.ResultPage })),
);
const AuditPage = lazyWithReload(() =>
  import('@/pages/audit-page').then((module) => ({ default: module.AuditPage })),
);
const HistoryPage = lazyWithReload(() =>
  import('@/pages/history-page').then((module) => ({ default: module.HistoryPage })),
);
const SettingsPage = lazyWithReload(() =>
  import('@/pages/settings-page').then((module) => ({ default: module.SettingsPage })),
);
const AssistantPage = lazyWithReload(() =>
  import('@/pages/assistant-page').then((module) => ({ default: module.AssistantPage })),
);
const BatchPage = lazyWithReload(() =>
  import('@/pages/batch-page').then((module) => ({ default: module.BatchPage })),
);
const SourcesPage = lazyWithReload(() =>
  import('@/pages/sources-page').then((module) => ({ default: module.SourcesPage })),
);
const SourceDetailPage = lazyWithReload(() =>
  import('@/pages/source-detail-page').then((module) => ({ default: module.SourceDetailPage })),
);
const SchedulesPage = lazyWithReload(() =>
  import('@/pages/schedules-page').then((module) => ({ default: module.SchedulesPage })),
);
const ScheduleDetailPage = lazyWithReload(() =>
  import('@/pages/schedule-detail-page').then((module) => ({ default: module.ScheduleDetailPage })),
);
const ScheduleFormPage = lazyWithReload(() =>
  import('@/pages/schedule-form-page').then((module) => ({ default: module.ScheduleFormPage })),
);
const ScheduleRunPage = lazyWithReload(() =>
  import('@/pages/schedule-run-page').then((module) => ({ default: module.ScheduleRunPage })),
);
const LocalModelsPage = lazyWithReload(() =>
  import('@/pages/local-models-page').then((module) => ({ default: module.LocalModelsPage })),
);

/**
 * P6-A6/D4: every child route carries its own error boundary, so a render
 * failure (or a failed lazy chunk) degrades to that screen only — the shell
 * and its navigation keep working.
 */
const childRoutes = [
  { index: true, element: <HomePage /> },
  { path: 'conversions/:id', element: <ConversionPage /> },
  { path: 'conversions/:id/result', element: <ResultPage /> },
  { path: 'conversions/:id/audit', element: <AuditPage /> },
  { path: 'batches/:id', element: <BatchPage /> },
  { path: 'sources', element: <SourcesPage /> },
  { path: 'sources/:id', element: <SourceDetailPage /> },
  { path: 'schedules', element: <SchedulesPage /> },
  { path: 'schedules/new', element: <ScheduleFormPage /> },
  { path: 'schedules/:id', element: <ScheduleDetailPage /> },
  { path: 'schedules/:id/edit', element: <ScheduleFormPage /> },
  { path: 'schedule-runs/:id', element: <ScheduleRunPage /> },
  { path: 'history', element: <HistoryPage /> },
  { path: 'assistant', element: <AssistantPage /> },
  { path: 'settings', element: <SettingsPage /> },
  { path: 'settings/local-models', element: <LocalModelsPage /> },
  { path: '*', element: <NotFoundPage /> },
].map((route) => ({ ...route, errorElement: <RouteError /> }));

/**
 * The router uses the same base Vite used for the assets (`BASE_URL`, `/` by
 * default), so links keep working if the SPA is served from a sub-path.
 */
const routerBase = (import.meta.env.BASE_URL || '/').replace(/\/+$/, '') || '/';

export const router = createBrowserRouter(
  [
    {
      path: '/',
      element: <AppShell />,
      errorElement: <RouteError />,
      children: childRoutes,
    },
  ],
  { basename: routerBase },
);

export function App() {
  return <RouterProvider router={router} />;
}
