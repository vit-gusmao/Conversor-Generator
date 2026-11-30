import { Body, Controller, Delete, Get, Headers, HttpCode, HttpStatus, Param, Post, Query, Res, StreamableFile, UseGuards } from '@nestjs/common';
import type { BundleSummary, CreateBundleRequest } from '@pdf2x/contracts';
import type { Response } from 'express';

import { OptionalJwtGuard } from '../../auth/guards/optional-jwt.guard';
import { CurrentUser } from '../../common/decorators/current-user.decorator';
import { contentDisposition } from '../../common/content-disposition';
import { ApiError } from '../../common/errors/api-error';
import type { AuthenticatedUser } from '../../common/request-context';
import { BundlesService } from './bundles.service';

@Controller('bundles')
@UseGuards(OptionalJwtGuard)
export class BundlesController {
  constructor(private readonly bundles: BundlesService) {}

  @Post()
  @HttpCode(HttpStatus.ACCEPTED)
  create(
    @Body() body: CreateBundleRequest,
    @CurrentUser() user: AuthenticatedUser | undefined,
    @Headers('idempotency-key') idempotencyKey?: string,
  ): Promise<BundleSummary> {
    if (!user) throw ApiError.unauthenticated();
    return this.bundles.create(user, body, idempotencyKey);
  }

  @Get()
  list(
    @CurrentUser() user: AuthenticatedUser | undefined,
    @Query('batch_id') batchId?: string,
    @Query('limit') limit?: string,
  ) {
    if (!user) throw ApiError.unauthenticated();
    return this.bundles.list(user, batchId, Math.min(Math.max(Number(limit) || 50, 1), 200));
  }

  @Get(':id')
  get(@Param('id') id: string, @CurrentUser() user: AuthenticatedUser | undefined) {
    if (!user) throw ApiError.unauthenticated();
    return this.bundles.get(user, id);
  }

  @Get(':id/download')
  async download(
    @Param('id') id: string,
    @CurrentUser() user: AuthenticatedUser | undefined,
    @Res({ passthrough: true }) response: Response,
  ): Promise<StreamableFile> {
    if (!user) throw ApiError.unauthenticated();
    const file = await this.bundles.download(user, id);
    response.setHeader('Content-Type', file.contentType);
    response.setHeader('Content-Disposition', contentDisposition(file.filename));
    response.setHeader('Cache-Control', 'no-store');
    response.setHeader('X-Content-Type-Options', 'nosniff');
    if (file.contentLength) response.setHeader('Content-Length', String(file.contentLength));
    return new StreamableFile(file.stream);
  }

  @Delete(':id')
  @HttpCode(HttpStatus.NO_CONTENT)
  async delete(@Param('id') id: string, @CurrentUser() user: AuthenticatedUser | undefined): Promise<void> {
    if (!user) throw ApiError.unauthenticated();
    await this.bundles.delete(user, id);
  }
}
