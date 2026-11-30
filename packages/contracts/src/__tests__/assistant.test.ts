import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { AssistantStatusSchema, ChatAttachmentListSchema, ChatDocumentsSchema, ReplaceChatDocumentsSchema } from '../assistant';

const fixture = JSON.parse(readFileSync(fileURLToPath(new URL('../../fixtures/assistant.json', import.meta.url)), 'utf8')) as Record<string, unknown>;

describe('assistant contract fixtures', () => {
  it('accepts standalone attachment, document, and status payloads', () => {
    expect(ChatAttachmentListSchema.parse(fixture.attachments)).toEqual(fixture.attachments);
    expect(ChatDocumentsSchema.parse(fixture.documents)).toEqual(fixture.documents);
    expect(AssistantStatusSchema.parse(fixture.assistant_status)).toEqual(fixture.assistant_status);
  });
  it('limits the replacement payload to conversion references', () => {
    expect(ReplaceChatDocumentsSchema.safeParse({ documents: [{ conversion_id: 'conv-1' }] }).success).toBe(true);
    expect(ReplaceChatDocumentsSchema.safeParse({ conversion_ids: ['conv-1'] }).success).toBe(false);
  });
  it('models optional assistant resource caps as nullable bounded integers', () => {
    const status = AssistantStatusSchema.parse(fixture.assistant_status);
    expect(status.gpu_layers).toBe(0);
    expect(status.batch_size).toBe(128);
    expect(AssistantStatusSchema.safeParse({ ...status, gpu_layers: null, batch_size: null }).success).toBe(true);
    expect(AssistantStatusSchema.safeParse({ ...status, gpu_layers: -1 }).success).toBe(false);
    expect(AssistantStatusSchema.safeParse({ ...status, batch_size: 0 }).success).toBe(false);
  });
});
