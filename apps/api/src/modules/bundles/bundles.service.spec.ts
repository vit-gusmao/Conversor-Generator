import { BundlesService } from './bundles.service';
import type { PrismaService } from '../../database/prisma.service';
import type { ConverterClient } from '../conversions/converter.client';
import type { AuthenticatedUser } from '../../common/request-context';

const OWNER: AuthenticatedUser = { id: 'owner-1', role: 'owner' } as AuthenticatedUser;

describe('BundlesService', () => {
  function setup() {
    const conversion = {
      id: 'conv-1', ownerId: OWNER.id, activeRunId: 'run-1',
      document: { filename: 'relatorio.pdf' }, runs: [{ id: 'run-1' }],
    };
    const prisma = {
      conversion: { findMany: jest.fn().mockResolvedValue([conversion]) },
      batch: { findFirst: jest.fn() },
    };
    const converter = {
      createBundle: jest.fn().mockResolvedValue({
        bundle_id: 'bundle-1', owner_id: OWNER.id, batch_id: null, kind: 'zip', formats: ['txt'],
        consolidated_format: null, status: 'queued', progress: 0, filename: null, size_bytes: null,
        included_count: 0, skipped: [], error_code: null, created_at: '2026-11-29T00:00:00Z', expires_at: null,
      }),
    };
    return {
      service: new BundlesService(prisma as unknown as PrismaService, converter as unknown as ConverterClient),
      prisma, converter,
    };
  }

  it('validates selection ownership and forwards the engine run metadata', async () => {
    const { service, converter } = setup();
    const result = await service.create(OWNER, { conversion_ids: ['conv-1'], kind: 'zip', formats: ['txt'] }, 'key-1');
    expect(converter.createBundle).toHaveBeenCalledWith(expect.objectContaining({
      owner_id: OWNER.id,
      items: [{ conversion_id: 'conv-1', run_id: 'run-1', display_name: 'relatorio.pdf' }],
    }), 'key-1');
    expect(result.bundle_id).toBe('bundle-1');
  });

  it('rejects a selection containing another owner’s conversion', async () => {
    const { service, prisma, converter } = setup();
    prisma.conversion.findMany.mockResolvedValue([]);
    await expect(service.create(OWNER, { conversion_ids: ['foreign'], kind: 'zip', formats: ['txt'] })).rejects.toMatchObject({ status: 404 });
    expect(converter.createBundle).not.toHaveBeenCalled();
  });

  it('rejects malformed bundle requests before querying conversion rows', async () => {
    const { service, prisma } = setup();
    await expect(service.create(OWNER, { conversion_ids: ['conv-1'], kind: 'zip' } as never)).rejects.toMatchObject({ status: 400 });
    expect(prisma.conversion.findMany).not.toHaveBeenCalled();
  });
});
