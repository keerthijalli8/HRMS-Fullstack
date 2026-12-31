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

if (typeof globalThis.localStorage === 'undefined') {
  Object.defineProperty(globalThis, 'localStorage', { value: makeStorage(), configurable: true });
}
if (typeof globalThis.sessionStorage === 'undefined') {
  Object.defineProperty(globalThis, 'sessionStorage', { value: makeStorage(), configurable: true });
}
if (typeof globalThis.window === 'undefined') {
  Object.defineProperty(globalThis, 'window', {
    value: {
      dispatchEvent: () => true,
      addEventListener: () => {},
      removeEventListener: () => {},
      localStorage: globalThis.localStorage,
      sessionStorage: globalThis.sessionStorage,
    },
    configurable: true,
  });
}

const {
  API_BASE,
  apiDownloadBlob,
  setStoredToken,
  setStoredRefreshToken,
} = await import('./client.js');

describe('BUG-10-07: apiDownloadBlob authenticated PDF download', () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    globalThis.localStorage.clear();
    globalThis.sessionStorage.clear();
    setStoredToken('expired-access-token');
    setStoredRefreshToken('valid-refresh-token');
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    setStoredToken(null);
    setStoredRefreshToken(null);
    vi.restoreAllMocks();
  });

  it('uses canonical API_BASE, attaches Authorization, refreshes on 401, and returns PDF blob', async () => {
    const calls = [];
    globalThis.fetch = vi.fn(async (url, opts) => {
      calls.push({ url, opts });
      if (calls.length === 1) {
        return new Response(JSON.stringify({ message: 'Expired' }), {
          status: 401,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (String(url).includes('/v1/auth/refresh')) {
        return new Response(
          JSON.stringify({ accessToken: 'new-access-token', refreshToken: 'new-refresh-token' }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }
      return new Response(new Uint8Array([0x25, 0x50, 0x44, 0x46]), {
        status: 200,
        headers: {
          'Content-Type': 'application/pdf',
          'Content-Disposition': 'attachment; filename="Payslip_SLP_1_2026-12.pdf"',
        },
      });
    });

    const result = await apiDownloadBlob('/v1/payroll/payslips/SLP_1/pdf', {
      expectedContentType: 'application/pdf',
    });

    expect(calls[0].url).toBe(`${API_BASE}/v1/payroll/payslips/SLP_1/pdf`);
    expect(calls[0].opts.headers.Authorization).toBe('Bearer expired-access-token');
    expect(calls[2].opts.headers.Authorization).toBe('Bearer new-access-token');
    expect(result.filename).toBe('Payslip_SLP_1_2026-12.pdf');
    expect(result.contentType).toContain('application/pdf');
    expect(result.blob.size).toBe(4);
  });

  it('rejects HTML login page responses instead of returning them as PDF', async () => {
    globalThis.fetch = vi.fn(async () =>
      new Response('<!doctype html><html><body>Login</body></html>', {
        status: 200,
        headers: { 'Content-Type': 'text/html; charset=utf-8' },
      })
    );

    await expect(
      apiDownloadBlob('/v1/payroll/payslips/SLP_1/pdf', { expectedContentType: 'application/pdf' })
    ).rejects.toThrow(/HTML response/i);
  });
});
