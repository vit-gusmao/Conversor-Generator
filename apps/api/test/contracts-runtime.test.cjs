const { strict: assert } = require('node:assert');
const { test } = require('node:test');
const { ChatAttachmentSchema } = require('@pdf2x/contracts');

test('built API can load the contracts package through its CommonJS export', () => {
  const attachment = {
    attachment_id: 'att-runtime-smoke',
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
