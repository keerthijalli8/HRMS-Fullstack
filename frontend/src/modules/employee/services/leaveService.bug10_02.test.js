import { describe, it, expect, vi, beforeEach } from 'vitest';

const mockGet = vi.fn();

vi.mock('../../../api/index.js', () => ({
  apiClient: {
    get: (...args) => mockGet(...args),
    post: vi.fn(),
  },
  hasBackendSession: () => true,
}));

const { leaveService } = await import('./leaveService.js');

describe('BUG-10-02: leaveService balance error handling', () => {
  beforeEach(() => {
    mockGet.mockReset();
  });

  it('throws instead of silently returning zero balance when getBalances API fails', async () => {
    mockGet.mockRejectedValueOnce(new Error('503 Service Unavailable'));
    await expect(leaveService.getBalances()).rejects.toThrow(/503 Service Unavailable|Unable to load leave balances/i);
  });

  it('throws instead of silently returning EMPTY_BALANCES when getLeaveDashboardData API fails', async () => {
    mockGet.mockRejectedValueOnce(new Error('Network error'));
    await expect(leaveService.getLeaveDashboardData()).rejects.toThrow(/Network error|Unable to load leave balances/i);
  });
});
