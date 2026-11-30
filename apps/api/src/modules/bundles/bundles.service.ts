import { randomUUID } from 'node:crypto';
import { Injectable } from '@nestjs/common';
import { CreateBundleRequestSchema, type BundleListResponse, type BundleSummary, type CreateBundleRequest } from '@pdf2x/contracts';

import { ApiError } from '../../common/errors/api-error';
import type { AuthenticatedUser } from '../../common/request-context';
import { PrismaService } from '../../database/prisma.service';
import { ConverterClient, type CreateEngineBundleRequest, type DownloadPayload } from '../conversions/converter.client';

@Injectable()
export class BundlesService {
  constructor(private readonly prisma: PrismaService, private readonly converter: ConverterClient) {}

  async create(user: AuthenticatedUser, raw: CreateBundleRequest, idempotencyKey?: string): Promise<BundleSummary> {
    const parsed = CreateBundleRequestSchema.safeParse(raw);
    if (!parsed.success) {
      throw ApiError.badRequest('INVALID_OPTION', { issues: parsed.error.issues.map((issue) => ({ path: issue.path, message: issue.message })) });
    }
    const request = parsed.data;
    const conversions = await this.resolveSelection(user, request);
    if (conversions.length === 0) throw ApiError.badRequest('INVALID_OPTION', { reason: 'no_conversions' });

    const payload: CreateEngineBundleRequest = {
      owner_id: user.id,
      batch_id: request.batch_id ?? null,
      kind: request.kind,
      formats: request.formats ?? [],
      consolidated_format: request.consolidated_format ?? null,
      options: request.options,
      items: conversions.flatMap((conversion) => {
        const runId = conversion.activeRunId ?? conversion.runs[0]?.id;
        if (!runId) return [];
        return [{ conversion_id: conversion.id, run_id: runId, display_name: conversion.document.filename }];
      }),
    };
    if (payload.items.length === 0) throw ApiError.conflict('NOT_READY', { reason: 'no_conversion_runs' });
    return this.converter.createBundle(payload, idempotencyKey?.trim() || randomUUID());
  }

  async list(user: AuthenticatedUser, batchId?: string, limit = 50): Promise<BundleListResponse> {
    return this.converter.listBundles(user.id, batchId, limit);
  }

  async get(user: AuthenticatedUser, bundleId: string): Promise<BundleSummary> {
    return this.converter.getBundle(user.id, bundleId);
  }

  async download(user: AuthenticatedUser, bundleId: string): Promise<DownloadPayload> {
    const bundle = await this.get(user, bundleId);
    if (bundle.status !== 'ready' || !bundle.filename) {
      throw ApiError.conflict('NOT_READY', { bundle_id: bundleId, status: bundle.status });
    }
    return this.converter.downloadBundle(user.id, bundleId, bundle.filename);
  }

  async delete(user: AuthenticatedUser, bundleId: string): Promise<void> {
    await this.get(user, bundleId);
    await this.converter.deleteBundle(user.id, bundleId);
  }

  private async resolveSelection(user: AuthenticatedUser, request: CreateBundleRequest) {
    if (request.batch_id) {
      const batch = await this.prisma.batch.findFirst({
        where: { id: request.batch_id, ownerId: user.id },
        include: {
          items: {
            where: { conversionId: { not: null } },
            include: { conversion: { include: { document: true, runs: { orderBy: { attempt: 'desc' }, take: 1 } } } },
          },
        },
      });
      if (!batch) throw ApiError.notFound({ resource: 'batch' });
      return batch.items.flatMap((item) => item.conversion ? [item.conversion] : []);
    }
    const ids = request.conversion_ids ?? [];
    const rows = await this.prisma.conversion.findMany({
      where: { id: { in: ids }, ownerId: user.id, deletedAt: null },
      include: { document: true, runs: { orderBy: { attempt: 'desc' }, take: 1 } },
    });
    if (rows.length !== new Set(ids).size) throw ApiError.notFound({ resource: 'conversion' });
    return rows;
  }
}
