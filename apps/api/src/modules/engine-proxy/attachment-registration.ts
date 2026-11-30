import { ApiError } from '../../common/errors/api-error';
import { ERROR_CODES } from '../../common/errors/error-codes';

const DEFAULT_TIMEOUT_MS = 10_000;
const DEFAULT_POLL_INTERVAL_MS = 100;

export interface AttachmentRegistrationWaitOptions {
  timeoutMs?: number;
  pollIntervalMs?: number;
}

/**
 * Retries only the bridge response that says the enqueue payload is not
 * persisted yet. Other conflicts are terminal for this request.
 */
export async function registerAttachmentWhenEnqueued<T>(
  register: () => Promise<T>,
  options: AttachmentRegistrationWaitOptions = {},
): Promise<T> {
  const timeoutMs = Math.max(0, options.timeoutMs ?? DEFAULT_TIMEOUT_MS);
  const pollIntervalMs = Math.max(1, options.pollIntervalMs ?? DEFAULT_POLL_INTERVAL_MS);
  const deadline = Date.now() + timeoutMs;

  while (true) {
    try {
      return await register();
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 409 && (error.code as string) === 'CONVERSION_ENQUEUE_PENDING')) {
        throw error;
      }
    }

    const remainingMs = deadline - Date.now();
    if (remainingMs <= 0) break;
    await new Promise<void>((resolve) => setTimeout(resolve, Math.min(pollIntervalMs, remainingMs)));
  }

  throw ApiError.conflict(ERROR_CODES.NOT_READY, {
    reason: 'converter_enqueue_metadata_not_visible',
    timeout_ms: timeoutMs,
  });
}
