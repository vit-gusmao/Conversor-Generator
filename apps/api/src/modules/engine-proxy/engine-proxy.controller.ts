import {
  Body,
  Controller,
  Delete,
  Get,
  HttpCode,
  HttpStatus,
  Param,
  Post,
  Query,
  Res,
  UseGuards,
} from '@nestjs/common';
import type { Response } from 'express';

import { CurrentUser } from '../../common/decorators/current-user.decorator';
import { contentDisposition } from '../../common/content-disposition';
import { ApiError } from '../../common/errors/api-error';
import { ERROR_CODES } from '../../common/errors/error-codes';
import type { AuthenticatedUser } from '../../common/request-context';
import { OptionalJwtGuard } from '../../auth/guards/optional-jwt.guard';

import { EngineProxyService } from './engine-proxy.service';
import { PrismaService } from '../../database/prisma.service';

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
  modelStatus(): Promise<unknown> {
    return this.proxy.json('/internal/v1/models/status');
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

  @Post('knowledge/index-jobs')
  @HttpCode(HttpStatus.ACCEPTED)
  async createIndexJob(
    @Body() body: unknown,
    @CurrentUser() user: AuthenticatedUser | undefined,
  ): Promise<unknown> {
    const owner = requireUser(user);
    // Full mode (T6): conversions live in Prisma, so the engine cannot resolve
    // conversion_ids from its own tables. The gateway verifies ownership and
    // hands the engine authorized references instead of raw ids.
    const payload = (body ?? {}) as { conversion_ids?: unknown; source_paths?: unknown };
    const conversionIds = Array.isArray(payload.conversion_ids)
      ? payload.conversion_ids.map(String)
      : [];
    const documents: Array<Record<string, unknown>> = [];
    let chunks = 0;
    let failed = 0;
    for (const conversionId of conversionIds) {
      // The filename lives on the Document row; Conversion has no filename column.
      const conversion = (await this.prisma.conversion.findFirst({
        where: { id: conversionId, ownerId: owner.id, deletedAt: null },
        include: { document: true },
      })) as {
        id: string;
        documentId: string;
        activeRunId: string | null;
        document: { filename: string } | null;
      } | null;
      if (!conversion) {
        documents.push({ conversion_id: conversionId, status: 'not_found', chunks: 0 });
        failed += 1;
        continue;
      }
      const result = (await this.proxy.json('/internal/v1/knowledge/authorized-index', {
        method: 'POST',
        body: {
          owner_id: owner.id,
          conversion_id: conversion.id,
          document_id: conversion.documentId,
          run_id: conversion.activeRunId,
          filename: conversion.document?.filename ?? null,
        },
        ownerId: owner.id,
      })) as { chunks?: number; status?: string };
      documents.push({ conversion_id: conversion.id, ...result });
      chunks += Number(result.chunks ?? 0);
      if (result.status !== 'indexed') failed += 1;
    }
    return {
      documents,
      chunks,
      failed,
      indexed_at: new Date().toISOString(),
      source: { conversion_ids: conversionIds, source_paths: payload.source_paths ?? [] },
    };
  }

  @Get('knowledge/index-jobs/:jobId')
  async indexJob(
    @Param('jobId') jobId: string,
    @CurrentUser() user: AuthenticatedUser | undefined,
  ): Promise<unknown> {
    const owner = requireUser(user);
    return this.proxy.json(`/internal/v1/knowledge/index-jobs/${encodeURIComponent(jobId)}`, {
      ownerId: owner.id,
    });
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
