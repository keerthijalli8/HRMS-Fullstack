import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

const makeStorage = () => {
  const map = new Map();
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
    clear: () => map.clear(),
  };
};

const dispatched = [];
if (typeof globalThis.localStorage === 'undefined') {
  Object.defineProperty(globalThis, 'localStorage', { value: makeStorage(), configurable: true });
}
if (typeof globalThis.sessionStorage === 'undefined') {
  Object.defineProperty(globalThis, 'sessionStorage', { value: makeStorage(), configurable: true });
}
if (typeof globalThis.window === 'undefined') {
  Object.defineProperty(globalThis, 'window', {
    value: {
      dispatchEvent: (ev) => {
        dispatched.push(ev.type);
        return true;
      },
      addEventListener: () => {},
      removeEventListener: () => {},
      localStorage: globalThis.localStorage,
      sessionStorage: globalThis.sessionStorage,
    },
    configurable: true,
  });
}

const { apiClient, setStoredToken, setStoredRefreshToken } = await import('./client.js');

describe('BUG-10-05: Timesheet auth & token-refresh regression tests', () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    dispatched.length = 0;
    globalThis.localStorage.clear();
    globalThis.sessionStorage.clear();
    setStoredToken('expired-token');
    setStoredRefreshToken('valid-refresh');
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    setStoredToken(null);
    setStoredRefreshToken(null);
    vi.restoreAllMocks();
  });

  it('refreshes expired access token on POST /v1/timesheets without dispatching hrms:auth-error', async () => {
    let call = 0;
    globalThis.fetch = vi.fn(async (url) => {
      call += 1;
      if (call === 1) {
        return new Response(JSON.stringify({ message: 'Token expired' }), {
          status: 401,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (String(url).includes('/v1/auth/refresh')) {
        return new Response(
          JSON.stringify({ accessToken: 'fresh-token', refreshToken: 'fresh-refresh' }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }
      return new Response(
        JSON.stringify({ success: true, id: 'TS_1', data: { id: 'TS_1', status: 'Pending' } }),
        { status: 201, headers: { 'Content-Type': 'application/json' } }
      );
    });

    const res = await apiClient.post('/v1/timesheets', {
      weekStart: '2026-12-28',
      weekEnd: '2027-01-03',
      totalHours: 40,
      entries: [],
      reason: 'Week work',
    });

    expect(res.success).toBe(true);
    expect(dispatched).not.toContain('hrms:auth-error');
  });

  it('dispatches hrms:permission-denied (NOT hrms:auth-error) on non-auth 403', async () => {
    globalThis.fetch = vi.fn(async () =>
      new Response(
        JSON.stringify({ code: 'FORBIDDEN', message: 'Employee is outside your authorized team.' }),
        { status: 403, headers: { 'Content-Type': 'application/json' } }
      )
    );

    await expect(apiClient.get('/v1/timesheets?employeeId=OTHER')).rejects.toThrow(/outside your authorized team/i);
    expect(dispatched).toContain('hrms:permission-denied');
    expect(dispatched).not.toContain('hrms:auth-error');
  });

  it('dispatches hrms:auth-error when refresh fails on 401', async () => {
    globalThis.fetch = vi.fn(async () =>
      new Response(JSON.stringify({ message: 'Invalid refresh token' }), {
        status: 401,
        headers: { 'Content-Type': 'application/json' },
      })
    );

    await expect(apiClient.post('/v1/timesheets', { weekStart: '2026-12-28', weekEnd: '2027-01-03', totalHours: 8, entries: [], reason: '' })).rejects.toThrow();
    expect(dispatched).toContain('hrms:auth-error');
  });
});
