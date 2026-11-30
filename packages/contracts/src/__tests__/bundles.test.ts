import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { BundleSummarySchema, CreateBundleRequestSchema } from '../bundles';

const FIXTURE = JSON.parse(readFileSync(fileURLToPath(new URL('../../fixtures/bundles.json', import.meta.url)), 'utf8')) as {
  requests: unknown[];
  responses: unknown[];
};

describe('bundle contract fixtures', () => {
  it('accepts the shared create requests', () => {
    for (const request of FIXTURE.requests) expect(CreateBundleRequestSchema.safeParse(request).success).toBe(true);
  });

  it('accepts the shared queued and ready responses', () => {
    for (const response of FIXTURE.responses) expect(BundleSummarySchema.safeParse(response).success).toBe(true);
  });

  it('rejects conflicting selection sources and incomplete export requests', () => {
    expect(CreateBundleRequestSchema.safeParse({ conversion_ids: ['c1'], batch_id: 'b1', kind: 'zip', formats: ['txt'] }).success).toBe(false);
    expect(CreateBundleRequestSchema.safeParse({ conversion_ids: ['c1'], kind: 'zip' }).success).toBe(false);
    expect(CreateBundleRequestSchema.safeParse({ conversion_ids: ['c1'], kind: 'consolidated' }).success).toBe(false);
  });
});
