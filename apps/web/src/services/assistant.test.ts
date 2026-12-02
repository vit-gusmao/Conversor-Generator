import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAuthSessionRecovery, setAuthTokenGetter } from '@/lib/api';
import { streamChatMessage } from '@/services/assistant';

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock);
  fetchMock.mockReset();
  setAuthTokenGetter(() => 'expired-token');
  setAuthSessionRecovery(null);
});

afterEach(() => {
  setAuthTokenGetter(() => null);
  setAuthSessionRecovery(null);
  vi.unstubAllGlobals();
});

describe('streamChatMessage', () => {
  it('renews and replays the POST once when auth fails before the SSE body starts', async () => {
    setAuthSessionRecovery(async () => {
      setAuthTokenGetter(() => 'renewed-token');
      return 'renewed-token';
    });
    fetchMock
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ error: { code: 'UNAUTHENTICATED', message: 'expired', details: {} } }),
          { status: 401, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response('data: {"type":"delta","content":"ok"}\n\n', {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        }),
      );
    const events: unknown[] = [];

    await streamChatMessage('conversation-1', { content: 'hello', request_id: 'request-1' }, {
      onEvent: (event) => events.push(event),
    });

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[0]?.[1]?.body).toBe(fetchMock.mock.calls[1]?.[1]?.body);
    expect(new Headers(fetchMock.mock.calls[0]?.[1]?.headers).get('Authorization')).toBe('Bearer expired-token');
    expect(new Headers(fetchMock.mock.calls[1]?.[1]?.headers).get('Authorization')).toBe('Bearer renewed-token');
    expect(events).toEqual([{ type: 'delta', content: 'ok' }]);
  });

  it('preserves an aborted stream request and does not renew auth', async () => {
    const renew = vi.fn(async () => 'renewed-token');
    setAuthSessionRecovery(renew);
    fetchMock.mockRejectedValue(new DOMException('aborted', 'AbortError'));
    const controller = new AbortController();

    await expect(
      streamChatMessage('conversation-1', { content: 'hello' }, { onEvent: vi.fn() }, controller.signal),
    ).rejects.toMatchObject({ name: 'AbortError' });

    expect(renew).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
