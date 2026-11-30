/** Public contracts for asynchronous bulk downloads and consolidated exports. */
import { z } from 'zod';

export const BUNDLE_KINDS = ['zip', 'consolidated'] as const;
export type BundleKind = (typeof BUNDLE_KINDS)[number];

export const BUNDLE_FORMATS = ['txt', 'fields_xlsx', 'fields_csv', 'xlsx', 'csv', 'original'] as const;
export type BundleFormat = (typeof BUNDLE_FORMATS)[number];

export const BUNDLE_STATUSES = ['queued', 'running', 'ready', 'failed', 'expired', 'cancelled'] as const;
export type BundleStatus = (typeof BUNDLE_STATUSES)[number];

export interface BundleOptions {
  one_row_per_document?: boolean;
  include_meta_columns?: boolean;
  csv_profile?: string;
  folders_by_document?: boolean;
}

export interface CreateBundleRequest {
  conversion_ids?: string[];
  batch_id?: string;
  kind: BundleKind;
  formats?: BundleFormat[];
  consolidated_format?: 'xlsx' | 'csv';
  options?: BundleOptions;
}

export interface BundleSkippedItem {
  conversion_id?: string;
  filename?: string;
  reason?: string;
  code?: string;
  [key: string]: unknown;
}

export interface BundleSummary {
  bundle_id: string;
  owner_id?: string;
  batch_id: string | null;
  kind: BundleKind;
  formats: BundleFormat[];
  consolidated_format: 'xlsx' | 'csv' | null;
  status: BundleStatus;
  progress: number;
  filename: string | null;
  size_bytes: number | null;
  included_count: number;
  skipped: BundleSkippedItem[];
  error_code: string | null;
  created_at: string;
  expires_at: string | null;
}

export interface BundleListResponse {
  items: BundleSummary[];
  total: number;
}

export const BundleOptionsSchema = z.object({
  one_row_per_document: z.boolean().optional(),
  include_meta_columns: z.boolean().optional(),
  csv_profile: z.string().optional(),
  folders_by_document: z.boolean().optional(),
}).strict();

export const CreateBundleRequestSchema = z.object({
  conversion_ids: z.array(z.string().min(1)).min(1).max(1000).optional(),
  batch_id: z.string().min(1).optional(),
  kind: z.enum(BUNDLE_KINDS),
  formats: z.array(z.enum(BUNDLE_FORMATS)).min(1).optional(),
  consolidated_format: z.enum(['xlsx', 'csv']).optional(),
  options: BundleOptionsSchema.optional(),
}).strict().superRefine((request, context) => {
  if (Boolean(request.batch_id) === Boolean(request.conversion_ids?.length)) {
    context.addIssue({ code: z.ZodIssueCode.custom, message: 'Informe batch_id ou conversion_ids, mas não ambos.' });
  }
  if (request.kind === 'zip' && !request.formats?.length) {
    context.addIssue({ code: z.ZodIssueCode.custom, path: ['formats'], message: 'ZIP exige pelo menos um formato.' });
  }
  if (request.kind === 'consolidated' && !request.consolidated_format) {
    context.addIssue({ code: z.ZodIssueCode.custom, path: ['consolidated_format'], message: 'Informe o formato consolidado.' });
  }
});

export const BundleSummarySchema = z.object({
  bundle_id: z.string().min(1),
  owner_id: z.string().optional(),
  batch_id: z.string().nullable(),
  kind: z.enum(BUNDLE_KINDS),
  formats: z.array(z.enum(BUNDLE_FORMATS)),
  consolidated_format: z.enum(['xlsx', 'csv']).nullable(),
  status: z.enum(BUNDLE_STATUSES),
  progress: z.number().min(0).max(1),
  filename: z.string().nullable(),
  size_bytes: z.number().int().nonnegative().nullable(),
  included_count: z.number().int().nonnegative(),
  skipped: z.array(z.record(z.string(), z.unknown())),
  error_code: z.string().nullable(),
  created_at: z.string(),
  expires_at: z.string().nullable(),
}).passthrough();

export const BundleListResponseSchema = z.object({
  items: z.array(BundleSummarySchema),
  total: z.number().int().nonnegative(),
}).strict();
