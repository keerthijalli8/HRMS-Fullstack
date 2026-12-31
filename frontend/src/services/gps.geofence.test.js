import { describe, it, expect, vi, afterEach } from 'vitest';
import { buildFallbackGpsLocation, captureUnifiedGpsLocation } from './gps.js';

describe('BUG-10-03: GPS Geofence Hardening', () => {
  const originalNavigator = globalThis.navigator;
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    Object.defineProperty(globalThis, 'navigator', { value: originalNavigator, configurable: true });
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it('never generates simulated fallback GPS coordinates', () => {
    expect(() => buildFallbackGpsLocation()).toThrow(/disabled/i);
  });

  it('blocks capture with clear error when GPS permission is denied', async () => {
    Object.defineProperty(globalThis, 'navigator', {
      value: {
        geolocation: {
          getCurrentPosition: (_ok, err) => err({ code: 1, message: 'User denied Geolocation' }),
        },
      },
      configurable: true,
    });

    await expect(captureUnifiedGpsLocation({ workMode: 'Office' })).rejects.toThrow(
      /permission was denied/i
    );
  });

  it('blocks capture with clear error when GPS times out', async () => {
    Object.defineProperty(globalThis, 'navigator', {
      value: {
        geolocation: {
          getCurrentPosition: (_ok, err) => err({ code: 3, message: 'Timeout expired' }),
        },
      },
      configurable: true,
    });

    await expect(captureUnifiedGpsLocation({ workMode: 'Office' })).rejects.toThrow(
      /timed out/i
    );
  });

  it('returns real non-simulated coordinates when browser GPS succeeds', async () => {
    globalThis.fetch = vi.fn().mockRejectedValue(new Error('offline'));
    Object.defineProperty(globalThis, 'navigator', {
      value: {
        geolocation: {
          getCurrentPosition: (ok) =>
            ok({
              coords: { latitude: 17.4435, longitude: 78.3772, accuracy: 12 },
              timestamp: Date.now(),
            }),
        },
      },
      configurable: true,
    });

    const loc = await captureUnifiedGpsLocation({ workMode: 'Office' });
    expect(loc.latitude).toBeCloseTo(17.4435, 4);
    expect(loc.longitude).toBeCloseTo(78.3772, 4);
    expect(loc.isSimulated).toBe(false);
    expect(loc.source).not.toBe('simulated_gps');
  });
});
