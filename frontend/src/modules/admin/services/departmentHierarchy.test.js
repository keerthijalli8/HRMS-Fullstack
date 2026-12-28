import { describe, expect, it, vi, beforeEach } from 'vitest';

const postMock = vi.fn();
const patchMock = vi.fn();
const hasSessionMock = vi.fn(() => true);

vi.mock('../../../api/index.js', () => ({
  apiClient: {
    post: (...args) => postMock(...args),
    patch: (...args) => patchMock(...args),
    get: vi.fn(),
    delete: vi.fn(),
  },
  hasBackendSession: () => hasSessionMock(),
}));

import { saveDepartment } from './departmentHierarchy.js';

describe('saveDepartment (BUG-09)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    hasSessionMock.mockReturnValue(true);
    const store = new Map();
    globalThis.localStorage = {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
      removeItem: (k) => store.delete(k),
      clear: () => store.clear(),
    };
  });

  it('saves department to backend API and returns normalized data on success', async () => {
    postMock.mockResolvedValueOnce({
      data: { id: 'DEPT_1', name: 'Quality', code: 'QA', status: 'Active' },
    });

    const result = await saveDepartment({ name: 'Quality', code: 'QA', status: 'Active' });
    expect(postMock).toHaveBeenCalledTimes(1);
    expect(result.source).toBe('postgres-api');
    expect(result.data.name).toBe('Quality');
  });

  it('propagates duplicate HTTP 400 error instead of swallowing it', async () => {
    const dupError = Object.assign(new Error('Department name or code already exists.'), { status: 400 });
    postMock.mockRejectedValueOnce(dupError);

    await expect(saveDepartment({ name: 'Quality', code: 'QA', status: 'Active' })).rejects.toThrow(
      'Department name or code already exists.'
    );
    expect(globalThis.localStorage.getItem('hrms-department-records')).toBeNull();
  });
});
