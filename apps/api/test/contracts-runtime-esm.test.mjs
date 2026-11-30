import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ChatAttachmentSchema } from '@pdf2x/contracts';

test('ESM consumers load the built contracts package export', () => {
  const attachment = {
    attachment_id: 'att-esm-runtime-smoke',
    filename: 'notes.txt',
    mime_type: 'text/plain',
    size_bytes: 5,
    kind: 'text',
    status: 'ready',
    conversion_id: null,
    error_code: null,
  };

  assert.deepEqual(ChatAttachmentSchema.parse(attachment), attachment);
});
