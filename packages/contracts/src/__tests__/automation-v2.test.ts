import { describe, expect, it } from 'vitest';
import { scheduleRuleV2Schema, automationOutputsSchema, folderTreeEntrySchema } from '../schedules';
import { parseSourceCreate } from '../sources';

describe('automation v2 contracts', () => {
  it('accepts anchored interval and multiple local times', () => {
    expect(scheduleRuleV2Schema.parse({ kind: 'interval', every: 6, unit: 'hours', anchor_at: '2026-11-29T08:00:00-03:00' })).toMatchObject({ every: 6 });
    expect(scheduleRuleV2Schema.parse({ kind: 'weekly', days: ['mon', 'wed', 'fri'], times: ['08:00', '18:30'] }).kind).toBe('weekly');
  });

  it('rejects an output folder without a granted writable root', () => {
    expect(automationOutputsSchema.safeParse({
      formats: ['xlsx'], consolidated: { enabled: false, format: 'xlsx', filename_template: '{automacao}_{data}' },
      write_to_folder: { enabled: true, root_id: null, relative_path: '', mirror_subfolders: true, conflict: 'suffix' }, collection_id: null,
    }).success).toBe(false);
  });

  it('accepts canonical csv for consolidated automation output', () => {
    expect(automationOutputsSchema.parse({
      formats: ['fields_xlsx'],
      consolidated: { enabled: true, format: 'csv', filename_template: '{automacao}_{data}' },
      write_to_folder: { enabled: false, root_id: null, relative_path: '', mirror_subfolders: true, conflict: 'suffix' },
      collection_id: null,
    }).consolidated.format).toBe('csv');
  });

  it('describes folders relative to the authorized root', () => {
    expect(folderTreeEntrySchema.parse({ name: '2026', relative_path: '2026', pdf_count_direct: 3, has_children: true }).relative_path).toBe('2026');
  });

  it('allows a directory source to select the authorized root itself', () => {
    expect(parseSourceCreate({ root_id: 'r1', relative_path: '', kind: 'directory', name: 'Notas' }).relative_path).toBe('');
  });
});
