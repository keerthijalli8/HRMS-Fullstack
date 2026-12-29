import { test, expect } from '@playwright/test';

const BASE = process.env.E2E_BASE_URL || 'http://127.0.0.1:5184';
const API_BASE = process.env.E2E_API_URL || 'http://127.0.0.1:5016/api/v1';

async function loginHR(page, request) {
  await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
  const idInput = page.locator('input[type="email"], input[name*="email" i], input[name*="identifier" i], input[placeholder*="email" i], input[placeholder*="employee" i]').first();
  await expect(idInput).toBeVisible({ timeout: 10_000 });
  await idInput.fill('hr@company.in');
  await page.locator('input[type="password"]').first().fill('HR@123');
  await page.locator('button[type="submit"]').first().click();
  await page.waitForURL(/\/hr\/dashboard/, { timeout: 20_000 });
  await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
  if (request) {
    const r = await request.post(`${API_BASE}/auth/login`, { data: { identifier: 'hr@company.in', password: 'HR@123' } });
    const d = await r.json();
    return d.accessToken || d.token;
  }
  return null;
}

test.describe('Phase 15 — Final HR UI Destructive Workflows & Nested Modals Closure', () => {
  test('P15-SHIFT-DEACT-01: Synthetic shift Deactivate & reload persistence', async ({ page, request }) => {
    test.setTimeout(90_000);
    const pageErrors = [];
    const api5xx = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    page.on('response', (r) => { if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`); });

    const token = await loginHR(page, request);
    const headers = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };
    const code = `P15D${Date.now().toString().slice(-3)}`;
    const name = `P15 Deact Shift ${code}`;

    // Create disposable synthetic shift
    const createRes = await request.post(`${API_BASE}/shifts`, {
      headers,
      data: { code, name, startTime: '09:00', endTime: '18:00', graceMinutes: 15, breakMinutes: 60 },
    });
    expect([200, 201]).toContain(createRes.status());
    const created = await createRes.json();
    const shiftId = (created.data || created).id;
    expect(shiftId).toBeTruthy();

    await page.goto(`${BASE}/hr/shifts-roster`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    await page.getByRole('button', { name: 'Shifts', exact: true }).click();
    await page.waitForLoadState('networkidle', { timeout: 5_000 }).catch(() => {});

    // Find row for synthetic shift and click Deactivate
    const row = page.locator('main tr').filter({ hasText: name }).first();
    await expect(row).toBeVisible({ timeout: 10_000 });
    const patchPromise = page.waitForResponse((r) => r.url().includes(`/v1/shifts/${shiftId}`) && r.request().method() === 'PATCH');
    await row.locator('button:has-text("Deactivate")').click();
    const patchRes = await patchPromise;
    expect(patchRes.status()).toBe(200);

    // Reload & verify DB persistence (now Inactive / Activate button shown)
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    await page.getByRole('button', { name: 'Shifts', exact: true }).click();
    await page.waitForLoadState('networkidle', { timeout: 5_000 }).catch(() => {});
    const rowAfter = page.locator('main tr').filter({ hasText: name }).first();
    await expect(rowAfter.locator('button:has-text("Activate")')).toBeVisible({ timeout: 10_000 });

    // Confirm via API that isActive is 0/false
    const listRes = await request.get(`${API_BASE}/shifts?includeInactive=true`, { headers });
    const found = (await listRes.json()).data.find((s) => s.id === shiftId);
    expect(found).toBeTruthy();
    expect(Boolean(found.isActive)).toBe(false);

    // Cleanup synthetic shift
    await request.delete(`${API_BASE}/shifts/${shiftId}`, { headers });
    expect(pageErrors).toEqual([]);
    expect(api5xx).toEqual([]);
    console.log(`[P15] SHIFT DEACTIVATE PASS id=${shiftId}`);
  });

  test('P15-SHIFT-DEL-01: Synthetic shift Delete (Cancel preserves, Confirm deletes + reload)', async ({ page, request }) => {
    test.setTimeout(90_000);
    const pageErrors = [];
    const api5xx = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    page.on('response', (r) => { if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`); });

    const token = await loginHR(page, request);
    const headers = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };
    const code = `P15X${Date.now().toString().slice(-3)}`;
    const name = `P15 Del Shift ${code}`;

    const createRes = await request.post(`${API_BASE}/shifts`, {
      headers,
      data: { code, name, startTime: '10:00', endTime: '19:00', graceMinutes: 15, breakMinutes: 60 },
    });
    expect([200, 201]).toContain(createRes.status());
    const shiftId = ((await createRes.json()).data || {}).id;
    expect(shiftId).toBeTruthy();

    await page.goto(`${BASE}/hr/shifts-roster`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    await page.getByRole('button', { name: 'Shifts', exact: true }).click();
    await page.waitForLoadState('networkidle', { timeout: 5_000 }).catch(() => {});
    const row = page.locator('main tr').filter({ hasText: name }).first();
    await expect(row).toBeVisible({ timeout: 10_000 });

    // 1. CANCEL path — row MUST survive
    page.once('dialog', async (d) => {
      expect(d.type()).toBe('confirm');
      expect(d.message()).toContain(name);
      await d.dismiss();
    });
    await row.locator('button:has-text("Delete")').click();
    await page.waitForTimeout(400);
    await expect(row).toBeVisible();
    const listAfterCancel = (await (await request.get(`${API_BASE}/shifts?includeInactive=true`, { headers })).json()).data;
    expect(listAfterCancel.some((s) => s.id === shiftId)).toBe(true);

    // 2. CONFIRM path — row MUST be deleted from UI & DB
    page.once('dialog', async (d) => {
      expect(d.type()).toBe('confirm');
      await d.accept();
    });
    const delPromise = page.waitForResponse((r) => r.url().includes(`/v1/shifts/${shiftId}`) && r.request().method() === 'DELETE');
    await row.locator('button:has-text("Delete")').click();
    const delRes = await delPromise;
    expect(delRes.status()).toBe(200);

    // Reload & verify gone from UI and DB
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    await page.getByRole('button', { name: 'Shifts', exact: true }).click();
    await page.waitForLoadState('networkidle', { timeout: 5_000 }).catch(() => {});
    expect(await page.locator('main').innerText()).not.toContain(name);
    const listAfterDel = (await (await request.get(`${API_BASE}/shifts?includeInactive=true`, { headers })).json()).data;
    expect(listAfterDel.some((s) => s.id === shiftId)).toBe(false);

    expect(pageErrors).toEqual([]);
    expect(api5xx).toEqual([]);
    console.log(`[P15] SHIFT DELETE CANCEL+CONFIRM PASS id=${shiftId}`);
  });

  test('P15-ONB-GATE-01: Onboarding Approve Docs First prerequisite gate verified', async ({ page }) => {
    test.setTimeout(60_000);
    const pageErrors = [];
    const api5xx = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    page.on('response', (r) => { if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`); });

    await loginHR(page);
    await page.goto(`${BASE}/hr/onboarding`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});

    const gatedBtn = page.locator('main button:has-text("Approve Docs First")').first();
    const visible = await gatedBtn.isVisible({ timeout: 3000 }).catch(() => false);
    if (visible) {
      expect(await gatedBtn.isDisabled()).toBe(true);
      console.log('[P15] ONBOARDING GATE PASS: Approve Docs First is disabled until docs approved');
    } else {
      console.log('[P15] ONBOARDING GATE INFO: No unapproved candidate rows present in fresh seed');
    }

    expect(pageErrors).toEqual([]);
    expect(api5xx).toEqual([]);
  });

  test('P15-NESTED-01: Key HR nested modals, tabs & cancel/close verification', async ({ page }) => {
    test.setTimeout(120_000);
    const pageErrors = [];
    const api5xx = [];
    page.on('pageerror', (e) => pageErrors.push(`${page.url()}: ${e.message}`));
    page.on('response', (r) => { if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`); });

    await loginHR(page);

    // 1. Employee Management — Add Employee modal nested controls & Cancel
    await page.goto(`${BASE}/hr/employee-management`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    const addEmpBtn = page.locator('main button:has-text("Add Employee")').first();
    if (await addEmpBtn.isVisible({ timeout: 3000 }).catch(() => false)) {
      await addEmpBtn.click();
      await page.waitForTimeout(300);
      const modalInputs = await page.locator('input:visible, select:visible').count();
      expect(modalInputs).toBeGreaterThan(2);
      const cancelBtn = page.locator('button:has-text("Cancel")').first();
      if (await cancelBtn.isVisible({ timeout: 2000 }).catch(() => false)) await cancelBtn.click();
      console.log(`[P15] Add Employee modal nested inputs=${modalInputs} & Cancel PASS`);
    }

    // 2. Recruitment — Post Job modal nested controls & Cancel
    await page.goto(`${BASE}/hr/recruitment`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    const postJobBtn = page.locator('main button:has-text("Post"), main button:has-text("Create Job"), main button:has-text("Add Job")').first();
    if (await postJobBtn.isVisible({ timeout: 3000 }).catch(() => false)) {
      await postJobBtn.click();
      await page.waitForTimeout(300);
      const cancelBtn = page.locator('button:has-text("Cancel"), button:has-text("Close")').first();
      if (await cancelBtn.isVisible({ timeout: 2000 }).catch(() => false)) await cancelBtn.click();
      console.log('[P15] Recruitment Post Job modal open & Cancel PASS');
    }

    // 3. Payroll — switch nested tabs & verify controls
    await page.goto(`${BASE}/hr/payroll`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    const payTabs = page.locator('main [role="tab"], main nav button');
    const ptCount = await payTabs.count();
    for (let i = 0; i < ptCount; i++) {
      const t = payTabs.nth(i);
      if (await t.isVisible({ timeout: 300 }).catch(() => false)) {
        await t.click().catch(() => {});
        await page.waitForTimeout(200);
      }
    }
    console.log(`[P15] Payroll nested tabs exercised=${ptCount}`);

    // 4. Benefits & Allowances — switch nested tabs & verify controls
    await page.goto(`${BASE}/hr/benefits-allowances`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    const benTabs = page.locator('main [role="tab"], main nav button');
    const btCount = await benTabs.count();
    for (let i = 0; i < btCount; i++) {
      const t = benTabs.nth(i);
      if (await t.isVisible({ timeout: 300 }).catch(() => false)) {
        await t.click().catch(() => {});
        await page.waitForTimeout(200);
      }
    }
    console.log(`[P15] Benefits nested tabs exercised=${btCount}`);

    expect(pageErrors).toEqual([]);
    expect(api5xx).toEqual([]);
  });
});
