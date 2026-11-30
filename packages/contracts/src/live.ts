/**
 * Zod schemas for the responses the engine actually produces (P6-D2/D8).
 *
 * `packages/contracts/fixtures/live/*.json` are captured from the running
 * standalone backend by `scripts/capture-contract-fixtures.py`; every capture
 * must validate here AND in `services/converter/tests/test_contract_live_fixtures.py`.
 * A fixture that stops validating means a contract drifted.
 */
import { z } from 'zod';

export const conversionStatusSchema = z.string();

export const documentInfoSchema = z.object({
  id: z.string(),
  filename: z.string(),
  mime_type: z.string(),
  size_bytes: z.number(),
  sha256: z.string(),
  page_count: z.number().nullable(),
  created_at: z.string(),
});

export const runInfoSchema = z.object({
  run_id: z.string(),
  attempt: z.number(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
});

export const errorInfoSchema = z
  .object({
    code: z.string(),
    message: z.string(),
    detail: z.unknown().nullable().optional(),
    retryable: z.boolean().optional(),
  })
  .nullable();

export const conversionDetailSchema = z.object({
  conversion_id: z.string(),
  status: conversionStatusSchema,
  stage: z.string(),
  progress: z.number(),
  progress_indeterminate: z.boolean(),
  quality: z.string(),
  document: documentInfoSchema,
  run: runInfoSchema,
  created_at: z.string(),
  updated_at: z.string(),
  error: errorInfoSchema.optional(),
  stats: z.unknown().nullable().optional(),
  links: z.record(z.string(), z.string()).optional(),
});

export const resultOverviewSchema = z.object({
  conversion_id: z.string(),
  run_id: z.string(),
  status: conversionStatusSchema,
  quality: z.string(),
  publication_status: z.string(),
  counts: z.object({
    pages: z.number(),
    tables: z.number(),
    sheets: z.number(),
    cells: z.number(),
    records: z.number(),
    fields: z.number(),
  }),
  available_formats: z.array(z.string()),
  default_sheet: z.string().nullable(),
  warning_counts: z.object({
    total: z.number(),
    error: z.number(),
    critical: z.number(),
    warning: z.number(),
  }),
  partial: z.boolean(),
  pages_failed: z.number(),
  pages_total: z.number(),
  download_url: z.string(),
  audit_url: z.string(),
});

export const conversionArtifactSchema = z.object({
  export_id: z.string(),
  format: z.string(),
  filename: z.string(),
  mime_type: z.string(),
  sha256: z.string(),
  size_bytes: z.number(),
  publication_status: z.string(),
  download_url: z.string().nullable(),
  warnings: z.array(z.unknown()).optional(),
  options: z.unknown().optional(),
  manifest: z.unknown().optional(),
});

export const exportsListSchema = z.object({
  items: z.array(conversionArtifactSchema),
  total: z.number(),
});

export const previewSchema = z.object({
  sheet: z.string(),
  headers: z.array(z.string()),
  rows: z.array(
    z.array(
      z.object({
        value: z.union([z.string(), z.number(), z.null()]),
        type: z.string(),
        display: z.string(),
      }),
    ),
  ),
  total_rows: z.number(),
  offset: z.number(),
  limit: z.number(),
});

export const sheetSummarySchema = z.object({
  id: z.string(),
  name: z.string(),
  kind: z.string(),
  rows: z.number(),
  columns: z.number(),
  source_page_count: z.number(),
  table_id: z.string().nullable(),
});

export const sheetPageSchema = z.object({
  items: z.array(sheetSummarySchema),
  next_cursor: z.string().nullable(),
  total: z.number(),
});

export const capabilityInputSchema = z.object({
  type: z.union([z.string(), z.array(z.string())]),
  formats: z.array(z.string()).optional(),
  group: z.string().optional(),
  outputs: z.array(z.string()),
  multipage: z.boolean(),
  available: z.boolean(),
  dependency: z.string().nullable().optional(),
  notes: z.string().nullable().optional(),
});

export const capabilityOutputSchema = z.object({
  format: z.string(),
  mime_type: z.string(),
  extension: z.string(),
  description: z.string(),
  available: z.boolean(),
});

export const capabilitiesSchema = z.object({
  inputs: z.array(capabilityInputSchema),
  outputs: z.array(capabilityOutputSchema),
  ocr: z.object({
    available: z.boolean(),
    selected: z.string().nullable(),
    engines: z.array(z.unknown()),
  }),
  limits: z.record(z.string(), z.union([z.number(), z.null()])),
  upload: z.record(z.string(), z.unknown()),
  assistant: z.object({
    enabled: z.boolean(),
    model: z.string(),
    local: z.boolean(),
  }),
  features: z.record(z.string(), z.unknown()),
});

export const settingsSchema = z.object({
  runtime_mode: z.string(),
  max_upload_bytes: z.number(),
  capabilities: z.unknown().optional(),
});

export const sseEventSchema = z.object({
  event_id: z.string(),
  conversion_id: z.string(),
  run_id: z.string().nullable(),
  sequence: z.number(),
  type: z.string(),
  status: z.string(),
  stage: z.string(),
  progress: z.number(),
  progress_indeterminate: z.boolean(),
  message: z.string(),
  payload: z.unknown(),
});

export const sseEventListSchema = z.object({
  items: z.array(sseEventSchema),
  total: z.number(),
});

export const liveFixtureSchemas: Record<string, z.ZodTypeAny> = {
  conversion: conversionDetailSchema,
  result_summary: resultOverviewSchema,
  exports: exportsListSchema,
  preview: previewSchema,
  sheets: sheetPageSchema,
  capabilities: capabilitiesSchema,
  settings: settingsSchema,
  events: sseEventListSchema,
};
