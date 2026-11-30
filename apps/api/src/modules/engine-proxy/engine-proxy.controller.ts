import {
  Body,
  Controller,
  Delete,
  Get,
  HttpCode,
  HttpStatus,
  UploadedFiles,
  Param,
  Post,
  Put,
  Query,
  Res,
  UseGuards,
  UseInterceptors,
} from '@nestjs/common';
import { FilesInterceptor } from '@nestjs/platform-express';
import { memoryStorage } from 'multer';
import type { Response } from 'express';

import { CurrentUser } from '../../common/decorators/current-user.decorator';
import { contentDisposition } from '../../common/content-disposition';
import { ApiError } from '../../common/errors/api-error';
import { ERROR_CODES } from '../../common/errors/error-codes';
import type { AuthenticatedUser } from '../../common/request-context';
import { OptionalJwtGuard } from '../../auth/guards/optional-jwt.guard';
import { sha256Hex } from '../../common/fingerprint';
import { ConverterClient } from '../conversions/converter.client';

import { EngineProxyService } from './engine-proxy.service';
import { registerAttachmentWhenEnqueued } from './attachment-registration';
import { PrismaService } from '../../database/prisma.service';
import { ConversionsService } from '../conversions/conversions.service';
import type { UploadedPdfFile } from '../conversions/dto/conversion-response.dto';

function requireUser(user: AuthenticatedUser | undefined): AuthenticatedUser {
  if (!user) throw ApiError.unauthenticated();
  return user;
}

/**
 * Parity routes for the engine features that are not part of the legacy
 * PDF→XLSX gateway contract: capabilities, TXT/CSV artifacts, knowledge base
 * and the local assistant.  The engine remains the owner of the data; the
 * gateway authenticates the user and forwards an owner id it has verified.
 */
@Controller()
@UseGuards(OptionalJwtGuard)
export class EngineProxyController {
  constructor(
    private readonly proxy: EngineProxyService,
    private readonly prisma: PrismaService,
    private readonly conversions: ConversionsService,
    private readonly converter: ConverterClient,
  ) {}

  @Get('capabilities')
  capabilities(): Promise<unknown> {
    return this.proxy.json('/internal/v1/capabilities');
  }

  @Get('conversions/:id/fields')
  async fieldsPreview(
    @Param('id') id: string,
    @Query('layout') layout: string | undefined,
    @Query('offset') offset: string | undefined,
    @Query('limit') limit: string | undefined,
    @CurrentUser() user: AuthenticatedUser | undefined,
  ): Promise<unknown> {
    const owner = requireUser(user);
    const runId = await this.proxy.runIdFor(owner.id, id);
    const params = new URLSearchParams();
    if (layout) params.set('layout', layout);
    if (offset) params.set('offset', offset);
    if (limit) params.set('limit', limit);
    const qs = params.toString();
    return this.proxy.json(
      `/internal/v1/runs/${encodeURIComponent(runId)}/fields${qs ? `?${qs}` : ''}`,
    );
  }

  @Get('conversions/:id/exports')
  async listExports(
    @Param('id') id: string,
    @CurrentUser() user: AuthenticatedUser | undefined,
  ): Promise<unknown> {
    const owner = requireUser(user);
    const runId = await this.proxy.runIdFor(owner.id, id);
    return this.proxy.json(`/internal/v1/runs/${encodeURIComponent(runId)}/exports`);
  }

  /** Plano 02/D1: enum dos contratos compartilhados. */
  static readonly EXPORT_FORMATS = new Set(['txt', 'csv', 'xlsx', 'fields_xlsx', 'fields_csv']);

  @Post('conversions/:id/exports')
  @HttpCode(HttpStatus.CREATED)
  async createExport(
    @Param('id') id: string,
    @Body() body: { format?: string; options?: Record<string, unknown> },
    @CurrentUser() user: AuthenticatedUser | undefined,
  ): Promise<unknown> {
    const owner = requireUser(user);
    // Plano 02/P2-T6: o formato é validado pelo enum dos contratos; formato
    // desconhecido é 400 aqui, conhecido demais para o motor é 400 do motor.
    const format = String(body?.format ?? '').toLowerCase();
    if (!EngineProxyController.EXPORT_FORMATS.has(format)) {
      throw ApiError.badRequest(ERROR_CODES.UNSUPPORTED_FORMAT, { format: body?.format });
    }
    const runId = await this.proxy.runIdFor(owner.id, id);
    return this.proxy.json(`/internal/v1/runs/${encodeURIComponent(runId)}/exports`, {
      method: 'POST',
      body: { format, options: body?.options ?? {} },
    });
  }

  @Get('conversions/:id/exports/:exportId/download')
  async downloadExport(
    @Param('id') id: string,
    @Param('exportId') exportId: string,
    @CurrentUser() user: AuthenticatedUser | undefined,
    @Res() res: Response,
  ): Promise<void> {
    const owner = requireUser(user);
    const runId = await this.proxy.runIdFor(owner.id, id);
    const file = await this.proxy.binary(
      `/internal/v1/runs/${encodeURIComponent(runId)}/exports/${encodeURIComponent(exportId)}/download`,
    );
    res.status(200);
    res.setHeader('Content-Type', file.contentType);
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Content-Disposition', contentDisposition(file.filename ?? 'exportacao'));
    res.send(file.body);
  }

  @Get('conversions/:id/text')
  async text(
    @Param('id') id: string,
    @Query('page') page: string | undefined,
    @Query('offset') offset: string | undefined,
    @Query('limit') limit: string | undefined,
    @CurrentUser() user: AuthenticatedUser | undefined,
  ): Promise<unknown> {
    const owner = requireUser(user);
    const runId = await this.proxy.runIdFor(owner.id, id);
    const search = new URLSearchParams();
    if (page) search.set('page', page);
    if (offset) search.set('offset', offset);
    if (limit) search.set('limit', limit);
    const query = search.toString();
    return this.proxy.json(
      `/internal/v1/runs/${encodeURIComponent(runId)}/text${query ? `?${query}` : ''}`,
    );
  }

  @Get('models/status')
  modelStatus(@CurrentUser() user: AuthenticatedUser | undefined): Promise<unknown> {
    const owner = requireUser(user);
    return this.proxy.json('/internal/v1/models/status', { ownerId: owner.id });
  }

  @Get('assistant/status')
  assistantStatus(@CurrentUser() user: AuthenticatedUser | undefined): Promise<unknown> {
    const owner = requireUser(user);
    return this.proxy.json('/internal/v1/models/status', { ownerId: owner.id });
  }

  @Get('models/activity')
  modelActivity(@CurrentUser() user: AuthenticatedUser | undefined): Promise<unknown> {
    const owner = requireUser(user);
    return this.proxy.json('/internal/v1/runtime/activity', { ownerId: owner.id });
  }

  /* ------------------------------------------------------------------ */
  /* Knowledge                                                          */
  /* ------------------------------------------------------------------ */

  @Get('knowledge/collections')
  async collections(@CurrentUser() user: AuthenticatedUser | undefined): Promise<unknown> {
    const owner = requireUser(user);
    return this.proxy.json('/internal/v1/knowledge/collections', { ownerId: owner.id });
  }

  @Post('knowledge/collections')
  @HttpCode(HttpStatus.CREATED)
  async createCollection(
    @Body() body: unknown,
    @CurrentUser() user: AuthenticatedUser | undefined,
  ): Promise<unknown> {
    const owner = requireUser(user);
    return this.proxy.json('/internal/v1/knowledge/collections', {
      method: 'POST',
      body,
      ownerId: owner.id,
    });
  }

  @Get('knowledge/collections/:collectionId')
  async collection(
    @Param('collectionId') collectionId: string,
    @CurrentUser() user: AuthenticatedUser | undefined,
  ): Promise<unknown> {
    const owner = requireUser(user);
    return this.proxy.json(`/internal/v1/knowledge/collections/${encodeURIComponent(collectionId)}`, { ownerId: owner.id });
  }

  @Get('knowledge/collections/:collectionId/documents')
  async collectionDocuments(
    @Param('collectionId') collectionId: string,
    @CurrentUser() user: AuthenticatedUser | undefined,
  ): Promise<unknown> {
    const owner = requireUser(user);
    return this.proxy.json(`/internal/v1/knowledge/collections/${encodeURIComponent(collectionId)}/documents`, { ownerId: owner.id });
  }

  @Post('knowledge/collections/:collectionId/documents')
  @HttpCode(HttpStatus.CREATED)
  async addCollectionDocument(
    @Param('collectionId') collectionId: string,
    @Body() body: unknown,
    @CurrentUser() user: AuthenticatedUser | undefined,
  ): Promise<unknown> {
    const owner = requireUser(user);
    const conversionId = String((body as { conversion_id?: unknown })?.conversion_id ?? '');
    const conversion = await this.prisma.conversion.findFirst({ where: { id: conversionId, ownerId: owner.id, deletedAt: null }, select: { id: true, activeRunId: true } });
    if (!conversion) throw ApiError.notFound({ resource: 'conversion' });
    return this.proxy.json(`/internal/v1/knowledge/collections/${encodeURIComponent(collectionId)}/documents`, {
      method: 'POST', ownerId: owner.id, body: { conversion_id: conversion.id, run_id: conversion.activeRunId },
    });
  }

  @Delete('knowledge/collections/:collectionId/documents/:conversionId')
  @HttpCode(HttpStatus.NO_CONTENT)
  async removeCollectionDocument(
    @Param('collectionId') collectionId: string,
    @Param('conversionId') conversionId: string,
    @CurrentUser() user: AuthenticatedUser | undefined,
    @Res() res: Response,
  ): Promise<void> {
    const owner = requireUser(user);
    await this.ownedConversion(owner.id, conversionId);
    await this.proxy.json(`/internal/v1/knowledge/collections/${encodeURIComponent(collectionId)}/documents/${encodeURIComponent(conversionId)}`, { method: 'DELETE', ownerId: owner.id });
    res.status(204).send();
  }

  @Delete('knowledge/collections/:collectionId')
  @HttpCode(HttpStatus.NO_CONTENT)
  async deleteCollection(
    @Param('collectionId') collectionId: string,
    @CurrentUser() user: AuthenticatedUser | undefined,
    @Res() res: Response,
  ): Promise<void> {
    const owner = requireUser(user);
    await this.proxy.json(
      `/internal/v1/knowledge/collections/${encodeURIComponent(collectionId)}`,
      { method: 'DELETE', ownerId: owner.id },
    );
    res.status(204).send();
  }

  /* ------------------------------------------------------------------ */
  /* Assistant                                                          */
  /* ------------------------------------------------------------------ */

  @Get('chat/conversations')
  async conversations(@CurrentUser() user: AuthenticatedUser | undefined): Promise<unknown> {
    const owner = requireUser(user);
    return this.proxy.json('/internal/v1/chat/conversations', { ownerId: owner.id });
  }

  @Post('chat/conversations')
  @HttpCode(HttpStatus.CREATED)
  async createConversation(
    @Body() body: unknown,
    @CurrentUser() user: AuthenticatedUser | undefined,
  ): Promise<unknown> {
    const owner = requireUser(user);
    return this.proxy.json('/internal/v1/chat/conversations', {
      method: 'POST',
      body,
      ownerId: owner.id,
    });
  }

  @Get('chat/conversations/:conversationId/attachments')
  async listAttachments(@Param('conversationId') conversationId: string, @CurrentUser() user: AuthenticatedUser | undefined): Promise<unknown> {
    const owner = requireUser(user);
    return this.proxy.json(`/internal/v1/chat/conversations/${encodeURIComponent(conversationId)}/attachments`, { ownerId: owner.id });
  }

  @Post('chat/conversations/:conversationId/attachments')
  @HttpCode(HttpStatus.ACCEPTED)
  @UseInterceptors(FilesInterceptor('files', 10, { storage: memoryStorage(), limits: { files: 10, fileSize: 50 * 1024 * 1024 } }))
  async uploadAttachments(
    @Param('conversationId') conversationId: string,
    @UploadedFiles() files: UploadedPdfFile[] | undefined,
    @CurrentUser() user: AuthenticatedUser | undefined,
  ): Promise<{ items: unknown[] }> {
    const owner = requireUser(user);
    if (!files?.length || files.length > 10) throw ApiError.badRequest(ERROR_CODES.INVALID_FILE, { reason: 'file_count' });
    const items: unknown[] = [];
    for (const file of files) {
      const ext = file.originalname.split('.').pop()?.toLowerCase() ?? '';
      if (['txt', 'md', 'csv', 'json'].includes(ext)) {
        let text: string;
        try { text = new TextDecoder('utf-8', { fatal: true }).decode(file.buffer); }
        catch { text = new TextDecoder('windows-1252').decode(file.buffer); }
        items.push(await this.proxy.json(`/internal/v1/chat/conversations/${encodeURIComponent(conversationId)}/attachments/text`, {
          method: 'POST', ownerId: owner.id, body: { owner_id: owner.id, filename: file.originalname, text },
        }));
      } else if (['pdf', 'png', 'jpg', 'jpeg', 'webp', 'tif', 'tiff', 'xlsx'].includes(ext)) {
        const idempotencyKey = `chat-attachment:${conversationId}:${sha256Hex(file.buffer)}`;
        const created = await this.conversions.create(owner, file, idempotencyKey, undefined, 'chat_attachment');
        const row = await this.prisma.conversion.findFirst({
          where: { id: created.conversion_id, ownerId: owner.id, deletedAt: null },
          select: {
            id: true,
            origin: true,
            activeRunId: true,
            document: { select: { id: true, filename: true, mimeType: true, sizeBytes: true, sha256: true, storageKey: true, pageCount: true } },
          },
        });
        if (!row?.activeRunId || row.origin !== 'chat_attachment' || !row.document) {
          throw ApiError.conflict(ERROR_CODES.NOT_READY, { resource: 'conversion_run' });
        }
        const run = await this.prisma.conversionRun.findFirst({
          where: { id: row.activeRunId, conversionId: row.id },
          select: { id: true, conversionId: true },
        });
        if (!run || run.conversionId !== row.id) {
          throw ApiError.conflict(ERROR_CODES.NOT_READY, { resource: 'conversion_run' });
        }
        await this.converter.waitForRun(row.activeRunId, row.id);
        const registerPath = '/internal/v1/chat/conversations/' + encodeURIComponent(conversationId) + '/attachments/register';
        items.push(await registerAttachmentWhenEnqueued(() => this.proxy.json(registerPath, {
          method: 'POST', ownerId: owner.id, body: {
            owner_id: owner.id,
            conversion_id: row.id,
            run_id: run.id,
            origin: row.origin,
            document_id: row.document.id,
            filename: row.document.filename,
            mime_type: row.document.mimeType,
            size_bytes: row.document.sizeBytes,
            sha256: row.document.sha256,
            storage_key: row.document.storageKey,
            page_count: row.document.pageCount,
          },
        })));
      } else throw ApiError.badRequest(ERROR_CODES.UNSUPPORTED_FORMAT, { extension: ext });
    }
    return { items };
  }

  @Delete('chat/conversations/:conversationId/attachments/:attachmentId')
  @HttpCode(HttpStatus.NO_CONTENT)
  async deleteAttachment(@Param('conversationId') conversationId: string, @Param('attachmentId') attachmentId: string, @CurrentUser() user: AuthenticatedUser | undefined, @Res() res: Response): Promise<void> {
    const owner = requireUser(user);
    await this.proxy.json(`/internal/v1/chat/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}`, { method: 'DELETE', ownerId: owner.id });
    res.status(204).send();
  }

  @Post('chat/conversations/:conversationId/attachments/:attachmentId/retry')
  @HttpCode(HttpStatus.ACCEPTED)
  async retryAttachment(@Param('conversationId') conversationId: string, @Param('attachmentId') attachmentId: string, @CurrentUser() user: AuthenticatedUser | undefined): Promise<unknown> {
    const owner = requireUser(user);
    return this.proxy.json(`/internal/v1/chat/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}/retry`, { method: 'POST', ownerId: owner.id });
  }

  @Get('chat/conversations/:conversationId/documents')
  async conversationDocuments(@Param('conversationId') conversationId: string, @CurrentUser() user: AuthenticatedUser | undefined): Promise<unknown> {
    const owner = requireUser(user);
    return this.proxy.json(`/internal/v1/chat/conversations/${encodeURIComponent(conversationId)}/documents`, { ownerId: owner.id });
  }

  @Put('chat/conversations/:conversationId/documents')
  async replaceConversationDocuments(@Param('conversationId') conversationId: string, @Body() body: { documents?: Array<{ conversion_id?: unknown }> }, @CurrentUser() user: AuthenticatedUser | undefined): Promise<unknown> {
    const owner = requireUser(user);
    const ids = [...new Set((body?.documents ?? []).map((document) => String(document.conversion_id ?? '')))];
    const documents: Array<{ conversion_id: string; run_id: string | null }> = [];
    for (const id of ids) {
      const row = await this.prisma.conversion.findFirst({ where: { id, ownerId: owner.id, deletedAt: null }, select: { id: true, activeRunId: true } });
      if (!row) throw ApiError.notFound({ resource: 'conversion' });
      documents.push({ conversion_id: row.id, run_id: row.activeRunId });
    }
    return this.proxy.json(`/internal/v1/chat/conversations/${encodeURIComponent(conversationId)}/documents`, { method: 'PUT', ownerId: owner.id, body: { documents } });
  }

  @Get('chat/conversations/:conversationId')
  async conversation(
    @Param('conversationId') conversationId: string,
    @CurrentUser() user: AuthenticatedUser | undefined,
  ): Promise<unknown> {
    const owner = requireUser(user);
    return this.proxy.json(
      `/internal/v1/chat/conversations/${encodeURIComponent(conversationId)}`,
      { ownerId: owner.id },
    );
  }

  private async ownedConversion(ownerId: string, conversionId: string) {
    const row = await this.prisma.conversion.findFirst({ where: { id: conversionId, ownerId, deletedAt: null }, select: { id: true } });
    if (!row) throw ApiError.notFound({ resource: 'conversion' });
    return row;
  }

  @Delete('chat/conversations/:conversationId')
  @HttpCode(HttpStatus.NO_CONTENT)
  async deleteConversation(
    @Param('conversationId') conversationId: string,
    @CurrentUser() user: AuthenticatedUser | undefined,
    @Res() res: Response,
  ): Promise<void> {
    const owner = requireUser(user);
    await this.proxy.json(
      `/internal/v1/chat/conversations/${encodeURIComponent(conversationId)}`,
      { method: 'DELETE', ownerId: owner.id },
    );
    res.status(204).send();
  }

  @Post('chat/conversations/:conversationId/messages')
  async chat(
    @Param('conversationId') conversationId: string,
    @Body() body: unknown,
    @CurrentUser() user: AuthenticatedUser | undefined,
    @Res() res: Response,
  ): Promise<void> {
    const owner = requireUser(user);
    await this.proxy.stream(
      res,
      `/internal/v1/chat/conversations/${encodeURIComponent(conversationId)}/messages`,
      { method: 'POST', body, ownerId: owner.id },
    );
  }
}
