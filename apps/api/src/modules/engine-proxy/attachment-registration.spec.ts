import { ApiError } from '../../common/errors/api-error';
import { ERROR_CODES } from '../../common/errors/error-codes';
import { registerAttachmentWhenEnqueued } from './attachment-registration';

function proxyError(code: string): ApiError {
  const error = ApiError.conflict(ERROR_CODES.NOT_READY);
  Object.defineProperty(error, 'code', { value: code });
  return error;
}

describe('registerAttachmentWhenEnqueued', () => {
  it('retries the explicit pending-enqueue response until the job payload is visible', async () => {
    const register = jest.fn()
      .mockRejectedValueOnce(proxyError('CONVERSION_ENQUEUE_PENDING'))
      .mockResolvedValueOnce({ attachment_id: 'att-1' });

    await expect(registerAttachmentWhenEnqueued(register, { timeoutMs: 100, pollIntervalMs: 1 }))
      .resolves.toEqual({ attachment_id: 'att-1' });
    expect(register).toHaveBeenCalledTimes(2);
  });

  it('returns an explicit NOT_READY error if the enqueue payload never appears', async () => {
    const register = jest.fn().mockRejectedValue(proxyError('CONVERSION_ENQUEUE_PENDING'));

    await expect(registerAttachmentWhenEnqueued(register, { timeoutMs: 5, pollIntervalMs: 1 }))
      .rejects.toMatchObject({ status: 409, code: 'NOT_READY', details: { reason: 'converter_enqueue_metadata_not_visible' } });
    expect(register).toHaveBeenCalled();
  });

  it('does not retry other conflicts or owner mismatches', async () => {
    const failure = proxyError('CONVERSION_JOB_MISMATCH');
    const register = jest.fn().mockRejectedValue(failure);

    await expect(registerAttachmentWhenEnqueued(register, { timeoutMs: 100, pollIntervalMs: 1 })).rejects.toBe(failure);
    expect(register).toHaveBeenCalledTimes(1);
  });
});
