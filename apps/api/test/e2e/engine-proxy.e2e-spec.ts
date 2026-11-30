import type { INestApplication } from '@nestjs/common';
import { Test } from '@nestjs/testing';
import request from 'supertest';

import { AppModule } from '../../src/app.module';
import { PrismaService } from '../../src/database/prisma.service';
import { ConverterClient } from '../../src/modules/conversions/converter.client';
import { ConversionsService } from '../../src/modules/conversions/conversions.service';
import { ApiError } from '../../src/common/errors/api-error';
import { sha256Hex } from '../../src/common/fingerprint';
import { FakePrisma } from '../helpers/fake-prisma';
import { AssistantStatusSchema, ChatAttachmentListSchema } from '@pdf2x/contracts';
import assistantFixture from '../../../../packages/contracts/fixtures/assistant.json';

/**
 * Engine proxy through the real HTTP stack. Only the outbound `fetch` to the
 * engine is replaced, so the proxy's status, header and body handling is what
 * gets exercised.
 */

const ENGINE = 'http://engine.local';
const TOKEN = 'token-e2e-proxy';

describe('Engine proxy (e2e)', () => {
  let app: INestApplication;
  let prisma: FakePrisma;
  let fetchSpy: jest.SpyInstance;
  let owner: string;
  let converter: { enqueue: jest.Mock; status: jest.Mock; waitForRun: jest.Mock; cancel: jest.Mock; health: jest.Mock; safeHealth: jest.Mock };
  let conversionService: { create: jest.Mock };
  const deviceId = 'device-proxy-0001';

  beforeAll(async () => {
    process.env.AUTH_MODE = 'optional';
    process.env.STORAGE_BACKEND = 'local';
    process.env.CONVERTER_INTERNAL_URL = ENGINE;
    process.env.CONVERTER_INTERNAL_TOKEN = TOKEN;

    prisma = new FakePrisma();
    converter = {
      enqueue: jest.fn(),
      status: jest.fn(),
      waitForRun: jest.fn(async (runId: string, conversionId: string) => ({ run_id: runId, conversion_id: conversionId, status: 'queued' })),
      cancel: jest.fn(),
      health: jest.fn(),
      safeHealth: jest.fn(),
    };
    conversionService = {
      create: jest.fn(async (user: { id: string }, _file: unknown, _key: unknown, _options: unknown, origin: string) => {
        prisma.conversions.push({
          id: 'conv-chat-pdf', documentId: 'doc-chat-pdf', ownerId: user.id,
          activeRunId: 'run-chat-pdf', origin, deletedAt: null,
          document: { id: 'doc-chat-pdf', filename: 'scan.pdf', mimeType: 'application/pdf', sizeBytes: 9,
            sha256: sha256Hex(Buffer.from('%PDF-1.4\n')), storageKey: 'documents/scan.pdf', pageCount: 1 },
        });
        prisma.runs.push({ id: 'run-chat-pdf', conversionId: 'conv-chat-pdf' });
        return { conversion_id: 'conv-chat-pdf' };
      }),
    };

    const moduleRef = await Test.createTestingModule({ imports: [AppModule] })
      .overrideProvider(PrismaService)
      .useValue(prisma)
      .overrideProvider(ConverterClient)
      .useValue(converter)
      .overrideProvider(ConversionsService)
      .useValue(conversionService)
      .compile();

    app = moduleRef.createNestApplication({ logger: false });
    app.setGlobalPrefix('api/v1');
    await app.init();

    const response = await request(app.getHttpServer())
      .post('/api/v1/auth/anonymous')
      .send({})
      .set('x-device-id', deviceId);
    owner = (response.body.user?.id ?? response.body.user_id) as string;
    expect(owner).toBeTruthy();
  });

  beforeEach(() => {
    fetchSpy = jest.spyOn(globalThis, 'fetch');
  });

  afterEach(() => {
    fetchSpy.mockRestore();
  });

  afterAll(async () => {
    await app.close();
  });

  it('answers a deleted knowledge collection with 204 (A-11)', async () => {
    fetchSpy.mockResolvedValueOnce(new Response(null, { status: 204 }));

    await request(app.getHttpServer())
      .delete('/api/v1/knowledge/collections/col-1')
      .set('x-device-id', deviceId)
      .expect(204);

    const [url, init] = fetchSpy.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(`${ENGINE}/internal/v1/knowledge/collections/col-1`);
    expect(init.method).toBe('DELETE');
    expect((init.headers as Record<string, string>)['x-internal-token']).toBe(TOKEN);
    expect((init.headers as Record<string, string>)['x-owner-id']).toBe(owner);
  });

  it('answers a deleted chat conversation with 204 (A-11)', async () => {
    fetchSpy.mockResolvedValueOnce(new Response('', { status: 200 }));

    await request(app.getHttpServer())
      .delete('/api/v1/chat/conversations/chat-1')
      .set('x-device-id', deviceId)
      .expect(204);
  });

  it('proxies chat text attachment registration using the verified owner', async () => {
    const attachment = assistantFixture.attachments.items[0];
    const payload = assistantFixture.attachments;
    fetchSpy.mockResolvedValueOnce(new Response(JSON.stringify(attachment), { status: 202 }));
    const response = await request(app.getHttpServer())
      .post('/api/v1/chat/conversations/chat-1/attachments')
      .set('x-device-id', deviceId)
      .attach('files', Buffer.from('hello'), { filename: 'notes.txt', contentType: 'text/plain' })
      .expect(202);
    expect(ChatAttachmentListSchema.parse(response.body)).toEqual(payload);
    const [url, init] = fetchSpy.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(`${ENGINE}/internal/v1/chat/conversations/chat-1/attachments/text`);
    expect((init.headers as Record<string, string>)['x-owner-id']).toBe(owner);
    expect(JSON.parse(String(init.body))).toEqual({ owner_id: owner, filename: 'notes.txt', text: 'hello' });
  });

  it('creates a chat-origin conversion and registers it with the engine for PDF attachments', async () => {
    const attachment = { attachment_id: 'att-pdf', filename: 'scan.pdf', mime_type: 'application/pdf', size_bytes: 9, kind: 'pdf', status: 'converting', conversion_id: 'conv-chat-pdf', error_code: null };
    fetchSpy
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: { code: 'CONVERSION_ENQUEUE_PENDING', message: 'Aguardando enqueue.' } }), { status: 409 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(attachment), { status: 202 }));
    converter.waitForRun.mockResolvedValueOnce({ run_id: 'run-chat-pdf', conversion_id: 'conv-chat-pdf', status: 'queued' });
    const response = await request(app.getHttpServer())
      .post('/api/v1/chat/conversations/chat-2/attachments')
      .set('x-device-id', deviceId)
      .attach('files', Buffer.from('%PDF-1.4\n'), { filename: 'scan.pdf', contentType: 'application/pdf' })
      .expect(202);
    expect(ChatAttachmentListSchema.parse(response.body).items[0]).toEqual(attachment);
    const [url, init] = fetchSpy.mock.calls[0] as [string, RequestInit];
    expect(fetchSpy).toHaveBeenCalledTimes(2);
    expect(url).toBe(`${ENGINE}/internal/v1/chat/conversations/chat-2/attachments/register`);
    expect(JSON.parse(String(init.body))).toEqual({
      owner_id: owner,
      conversion_id: 'conv-chat-pdf',
      run_id: 'run-chat-pdf',
      origin: 'chat_attachment',
      document_id: 'doc-chat-pdf',
      filename: 'scan.pdf',
      mime_type: 'application/pdf',
      size_bytes: 9,
      sha256: sha256Hex(Buffer.from('%PDF-1.4\n')),
      storage_key: 'documents/scan.pdf',
      page_count: 1,
    });
    expect(prisma.conversions.find((row) => row.id === 'conv-chat-pdf')?.origin).toBe('chat_attachment');
    expect(conversionService.create.mock.calls.at(-1)?.[2]).toBe(
      `chat-attachment:chat-2:${sha256Hex(Buffer.from('%PDF-1.4\n'))}`,
    );
    expect(converter.waitForRun).toHaveBeenCalledWith('run-chat-pdf', 'conv-chat-pdf');
  });

  it('validates the assistant status response against the shared fixture', async () => {
    fetchSpy.mockResolvedValueOnce(new Response(JSON.stringify(assistantFixture.assistant_status), { status: 200 }));
    const response = await request(app.getHttpServer()).get('/api/v1/assistant/status').set('x-device-id', deviceId).expect(200);
    expect(AssistantStatusSchema.parse(response.body)).toEqual(assistantFixture.assistant_status);
    const [url, init] = fetchSpy.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(`${ENGINE}/internal/v1/models/status`);
    expect((init.headers as Record<string, string>)['x-owner-id']).toBe(owner);
  });

  it('sanitises the export filename in Content-Disposition (S-05)', async () => {
    prisma.conversions.push({
      id: 'conv-export',
      documentId: 'doc-export',
      ownerId: owner,
      activeRunId: 'run-export',
      deletedAt: null,
      createdAt: new Date(),
      updatedAt: new Date(),
    });
    fetchSpy.mockResolvedValueOnce(
      new Response(Buffer.from('conteudo'), {
        status: 200,
        headers: {
          'content-type': 'application/octet-stream',
          // Decodes to: relatório"x.xlsx (quote and non-ASCII from the engine).
          'content-disposition': "attachment; filename*=UTF-8''rel%C3%B3rio%22x.xlsx",
        },
      }),
    );

    const response = await request(app.getHttpServer())
      .get('/api/v1/conversions/conv-export/exports/exp-1/download')
      .set('x-device-id', deviceId)
      .buffer(true)
      .parse((res, callback) => {
        const chunks: Buffer[] = [];
        res.on('data', (chunk: Buffer) => chunks.push(chunk));
        res.on('end', () => callback(null, Buffer.concat(chunks)));
      })
      .expect(200);

    expect(response.headers['content-disposition']).toBe(
      `attachment; filename="rel_rio_x.xlsx"; filename*=UTF-8''rel%C3%B3rio%22x.xlsx`,
    );
    expect(response.headers['x-content-type-options']).toBe('nosniff');
  });

  it('does not expose retired knowledge index routes', async () => {
    await request(app.getHttpServer()).post('/api/v1/knowledge/index-jobs').set('x-device-id', deviceId).send({ conversion_ids: ['conv-know'] }).expect(404);
  });

  it('does not reach the engine through a soft-deleted conversion (A-13)', async () => {
    prisma.conversions.push({
      id: 'conv-deleted',
      documentId: 'doc-deleted',
      ownerId: owner,
      activeRunId: 'run-deleted',
      deletedAt: new Date(),
      createdAt: new Date(),
      updatedAt: new Date(),
    });

    const response = await request(app.getHttpServer())
      .get('/api/v1/conversions/conv-deleted/text')
      .set('x-device-id', deviceId)
      .expect(404);

    expect(response.body.error.code).toBe('NOT_FOUND');
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});
