/**
 * Automation (schedules/occurrences) contracts (upgrade plan, docs 02/05).
 * ============================================================================
 * Daily rules are local wall-clock times in an explicit IANA timezone;
 * interval rules are anchored integer second counts in UTC. Occurrences are
 * unique per (schedule, revision, scheduled instant). Schedules never accept
 * shell commands or arbitrary actions — they drive import/conversion only.
 */

import { z } from 'zod';
import { ContractError } from './contract-errors';

const localTimeSchema = z.string().regex(/^([01]\d|2[0-3]):([0-5]\d)$/, 'local time deve ser HH:mm.');

export const MISFIRE_POLICIES = ['run_once_latest', 'skip'] as const;
export type MisfirePolicy = (typeof MISFIRE_POLICIES)[number];

export const OVERLAP_POLICIES = ['skip', 'queue_one'] as const;
export type OverlapPolicy = (typeof OVERLAP_POLICIES)[number];

export const SCHEDULE_RULE_KINDS = ['daily', 'interval', 'once', 'weekly', 'monthly'] as const;
export type ScheduleRuleKind = (typeof SCHEDULE_RULE_KINDS)[number];

/** Proposed initial bounds (doc 02 §6): 60 s to 365 days, integers only. */
export const INTERVAL_MIN_SECONDS = 60;
export const INTERVAL_MAX_SECONDS = 31_536_000;

export const RUN_STATES = [
  'queued',
  'running',
  'waiting_children',
  'cancelling',
  'succeeded',
  'partial',
  'no_changes',
  'failed',
  'cancelled',
  'skipped',
] as const;
export type RunState = (typeof RUN_STATES)[number];

export const RUN_TERMINAL_STATES: readonly RunState[] = [
  'succeeded',
  'partial',
  'no_changes',
  'failed',
  'cancelled',
  'skipped',
];

export function isTerminalRunState(state: RunState): boolean {
  return RUN_TERMINAL_STATES.includes(state);
}

export const RUN_PHASES = ['scan', 'snapshot', 'submit', 'convert', 'export', 'collect', 'finalize', 'index'] as const;
export type RunPhase = (typeof RUN_PHASES)[number];

export const RUN_TRIGGERS = ['schedule', 'manual', 'recovery'] as const;
export type RunTrigger = (typeof RUN_TRIGGERS)[number];

export interface DailyRule {
  kind: 'daily';
  /** Local wall-clock time `HH:mm` (24h) in the schedule timezone. */
  local_time: string;
}

export interface IntervalRule {
  kind: 'interval';
  every_seconds: number;
  /** UTC anchor; the calendar derives `anchor + n * interval`. */
  anchor_at: string | null;
}

export type ScheduleRule = DailyRule | IntervalRule;

export const AUTOMATION_OUTPUT_FORMATS = ['txt', 'fields_xlsx', 'fields_csv', 'xlsx'] as const;
export const scheduleRuleV2Schema = z.discriminatedUnion('kind', [
  z.object({ kind: z.literal('once'), at_local: z.string().regex(/^\d{4}-\d{2}-\d{2}T([01]\d|2[0-3]):[0-5]\d$/) }).strict(),
  z.object({ kind: z.literal('daily'), times: z.array(localTimeSchema).min(1).max(24) }).strict(),
  z.object({ kind: z.literal('weekly'), days: z.array(z.enum(['mon','tue','wed','thu','fri','sat','sun'])).min(1).max(7), times: z.array(localTimeSchema).min(1).max(24) }).strict(),
  z.object({ kind: z.literal('monthly'), days_of_month: z.array(z.number().int().min(1).max(31)).min(1).max(31), times: z.array(localTimeSchema).min(1).max(24) }).strict(),
  z.object({ kind: z.literal('interval'), every: z.number().int().min(1).max(525600), unit: z.enum(['minutes','hours','days']), anchor_at: z.string().datetime({ offset: true }) }).strict(),
]);
export type ScheduleRuleV2 = z.infer<typeof scheduleRuleV2Schema>;

export const automationOutputsSchema = z.object({
  formats: z.array(z.enum(AUTOMATION_OUTPUT_FORMATS)).min(1),
  consolidated: z.object({ enabled: z.boolean(), format: z.enum(['xlsx','csv']), filename_template: z.string().min(1).max(120) }).strict(),
  write_to_folder: z.object({ enabled: z.boolean(), root_id: z.string().min(1).nullable(), relative_path: z.string().max(1024), mirror_subfolders: z.boolean(), conflict: z.enum(['suffix','overwrite_generated','skip']) }).strict(),
  collection_id: z.string().min(1).nullable(),
}).strict().superRefine((value, ctx) => {
  if (value.write_to_folder.enabled && !value.write_to_folder.root_id) ctx.addIssue({ code: z.ZodIssueCode.custom, path: ['write_to_folder','root_id'], message: 'Uma raiz de escrita autorizada é obrigatória.' });
});
export type AutomationOutputs = z.infer<typeof automationOutputsSchema>;
export const folderTreeEntrySchema = z.object({ name: z.string(), relative_path: z.string(), pdf_count_direct: z.number().int().nonnegative(), has_children: z.boolean() }).strict();
export type FolderTreeEntry = z.infer<typeof folderTreeEntrySchema>;
export const sourceValidationV2Schema = z.object({ source_id: z.string(), ok: z.boolean(), available: z.boolean(), code: z.string().nullable(), message: z.string().nullable(), sample: z.array(z.object({ relative_path: z.string(), size_bytes: z.number(), mtime_ns: z.number() })), estimated_files: z.number(), estimated_bytes: z.number(), total_files: z.number().int().nonnegative(), total_bytes: z.number().nonnegative(), by_extension: z.record(z.string(), z.number().int().nonnegative()), truncated: z.boolean(), warnings: z.array(z.string()) });
export type SourceValidationV2 = z.infer<typeof sourceValidationV2Schema>;
export const automationSettingsSchema = z.object({ paused: z.boolean(), updated_at: z.string().nullable().optional() }).strict();
export type AutomationSettings = z.infer<typeof automationSettingsSchema>;

export interface ScheduleCreateRequest {
  name: string;
  source_id: string;
  rule: ScheduleRule;
  timezone: string;
  misfire_policy: MisfirePolicy;
  overlap_policy: OverlapPolicy;
  options: Record<string, unknown> | null;
  index_collection_id: string | null;
  outputs?: AutomationOutputs | null;
}

export interface ScheduleRecord extends ScheduleCreateRequest {
  id: string;
  owner_id: string;
  enabled: boolean;
  archived: boolean;
  /** Optimistic-concurrency revision; edits increment it. */
  revision: number;
  next_run_at: string | null;
  created_at: string;
  updated_at: string;
  rule_version?: number;
}

export interface SchedulePreviewResponse {
  next_occurrences: string[];
  timezone: string;
  rule: ScheduleRule;
}

export interface AutomationRunRecord {
  id: string;
  owner_id: string;
  schedule_id: string;
  schedule_revision: number;
  scheduled_for: string;
  trigger: RunTrigger;
  occurrence_key: string;
  state: RunState;
  phase: RunPhase | null;
  import_id: string | null;
  index_job_id: string | null;
  attempt: number;
  /** Fencing token; recovery bumps it so stale workers cannot finalize. */
  fence?: number;
  error: { code: string; message: string } | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface AutomationEvent {
  run_id: string;
  sequence: number;
  type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export const scheduleRuleSchema = z.discriminatedUnion('kind', [
  z.object({ kind: z.literal('daily'), local_time: localTimeSchema }).strict(),
  z
    .object({
      kind: z.literal('interval'),
      every_seconds: z.number(),
      anchor_at: z.string().nullable().optional(),
    })
    .strict(),
]);

export const scheduleCreateSchema = z
  .object({
    name: z.string().min(1).max(200),
    source_id: z.string().min(1).max(128),
    rule: scheduleRuleSchema,
    timezone: z.string().min(1).max(100),
    misfire_policy: z.enum(MISFIRE_POLICIES).optional().default('run_once_latest'),
    overlap_policy: z.enum(OVERLAP_POLICIES).optional().default('skip'),
    options: z.record(z.string(), z.unknown()).nullable().optional().default(null),
    index_collection_id: z.string().nullable().optional().default(null),
  })
  .strict();

/**
 * Validates the numeric bounds of an interval rule. Zod accepts any number,
 * so the plan bounds (integers, 60 s…365 d) are enforced here where both the
 * Python mirror and the fixture expectations align.
 */
function validateRuleBounds(rule: ScheduleRule): void {
  if (rule.kind !== 'interval') return;
  const seconds = rule.every_seconds;
  if (!Number.isSafeInteger(seconds) || typeof seconds !== 'number') {
    throw new ContractError('INVALID_SCHEDULE_RULE', 'every_seconds deve ser um número inteiro de segundos.', {
      every_seconds: seconds,
    });
  }
  if (seconds < INTERVAL_MIN_SECONDS || seconds > INTERVAL_MAX_SECONDS) {
    throw new ContractError(
      'INVALID_SCHEDULE_RULE',
      `every_seconds deve estar entre ${INTERVAL_MIN_SECONDS} e ${INTERVAL_MAX_SECONDS} (60 segundos a 365 dias).`,
      { every_seconds: seconds, min: INTERVAL_MIN_SECONDS, max: INTERVAL_MAX_SECONDS },
    );
  }
}

/**
 * Parses `POST /schedules` bodies with the same rejections as
 * `automation/types.py::validate_schedule_create`.
 *
 * @throws ContractError with `UNKNOWN_FIELD`, `INVALID_SCHEDULE_RULE` or
 *         `INVALID_TIMEZONE`.
 */
export function parseScheduleCreate(input: unknown): ScheduleCreateRequest {
  if (typeof input !== 'object' || input === null || Array.isArray(input)) {
    throw new ContractError('INVALID_PAYLOAD', 'O corpo deve ser um objeto JSON.');
  }
  const parsed = scheduleCreateSchema.safeParse(input);
  if (!parsed.success) {
    const extra = parsed.error.issues.filter((issue) => issue.code === 'unrecognized_keys');
    if (extra.length > 0) {
      const fields = (extra[0] as { keys?: string[] }).keys ?? [];
      throw new ContractError(
        'UNKNOWN_FIELD',
        'Campo desconhecido; agendamentos não executam comandos arbitrários.',
        { fields },
      );
    }
    throw new ContractError('INVALID_SCHEDULE_RULE', 'Regra de agendamento inválida.', {
      issues: parsed.error.issues.map((issue) => ({
        path: issue.path.join('.'),
        message: issue.message,
      })),
    });
  }
  const data = parsed.data;
  const rule = data.rule as ScheduleRule;
  validateRuleBounds(rule);
  try {
    // Timezone names are validated with Intl-backed data where available;
    // the canonical check happens server-side via `zoneinfo` + `tzdata`.
    const offset = new Intl.DateTimeFormat('en-US', { timeZone: data.timezone }).format(new Date());
    if (!offset) throw new RangeError();
  } catch {
    throw new ContractError('INVALID_TIMEZONE', `Fuso horário desconhecido: ${data.timezone}.`, {
      timezone: data.timezone,
    });
  }
  return {
    name: data.name,
    source_id: data.source_id,
    rule,
    timezone: data.timezone,
    misfire_policy: data.misfire_policy,
    overlap_policy: data.overlap_policy,
    options: data.options,
    index_collection_id: data.index_collection_id,
  };
}
