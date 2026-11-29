import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import { liveFixtureSchemas } from '../live';

// src/__tests__ → packages/contracts/fixtures/live
const LIVE_DIR = fileURLToPath(new URL('../../fixtures/live/', import.meta.url));

describe('live contract fixtures (P6-D2/D8)', () => {
  for (const [name, schema] of Object.entries(liveFixtureSchemas)) {
    it(`the backend capture ${name}.json validates against the contract`, () => {
      const raw = readFileSync(join(LIVE_DIR, `${name}.json`), 'utf-8');
      const parsed = schema.safeParse(JSON.parse(raw));
      expect(parsed.success, JSON.stringify(parsed.error?.issues?.slice(0, 5))).toBe(true);
    });
  }
});
