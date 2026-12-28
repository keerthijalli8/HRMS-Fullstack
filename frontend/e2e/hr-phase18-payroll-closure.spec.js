import { test, expect } from '@playwright/test';

const BASE = process.env.E2E_BASE_URL || 'http://127.0.0.1:5184';
const API_BASE = process.env.E2E_API_URL || 'http://127.0.0.1:5016/api/v1';

async function loginAs(page, email, password) {
  await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
  const idInput = page.locator('input[type="email"], input[name*="email" i], input[name*="identifier" i], input[placeholder*="email" i], input[placeholder*="employee" i]').first();
  await expect(idInput).toBeVisible({ timeout: 10_000 });
  await idInput.fill(email);
  await page.locator('input[type="password"]').first().fill(password);
  await page.locator('button[type="submit"]').first().click();
  await page.waitForURL((u) => !u.pathname.includes('/login'), { timeout: 20_000 });
  await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
}

test.describe('Phase 18 — HR Payroll UI End-to-End Closure', () => {
  test('P18-UI-01: Payroll dashboard, tabs, calculated provisional run & reload persistence', async ({ page, request }) => {
    test.setTimeout(90_000);
    const pageErrors = [];
    const api5xx = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    page.on('response', (r) => { if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`); });

    const authRes = await request.post(`${API_BASE}/auth/login`, { data: { identifier: 'hr@company.in', password: 'HR@123' } });
    const headers = { Authorization: `Bearer ${(await authRes.json()).accessToken}` };

    // Calculate synthetic payroll run for November 2027 (no attendance -> provisional)
    const calcRes = await request.post(`${API_BASE}/payroll/runs/calculate`, {
      headers,
      data: { payPeriod: 'November 2027' },
    });
    expect([200, 201, 409]).toContain(calcRes.status());

    await loginAs(page, 'hr@company.in', 'HR@123');
    await page.goto(`${BASE}/hr/payroll`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});

    // Exercise all payroll tabs
    const tabs = page.locator('main [role="tab"], main nav button');
    const tabCount = await tabs.count();
    for (let i = 0; i < tabCount; i++) {
      const t = tabs.nth(i);
      if (await t.isVisible({ timeout: 300 }).catch(() => false)) {
        await t.click();
        await page.waitForTimeout(250);
      }
    }

    // Reload and confirm Payroll page persists cleanly
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    expect((await page.locator('main').innerText()).length).toBeGreaterThan(20);

    expect(pageErrors).toEqual([]);
    expect(api5xx).toEqual([]);
    console.log(`[P18-UI] Payroll tabs=${tabCount} PASS`);
  });

  test('P18-UI-02: EMPLOYEE blocked from direct /hr/payroll route', async ({ page }) => {
    await loginAs(page, 'employee@company.in', 'Employee@123');
    await page.goto(`${BASE}/hr/payroll`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 6_000 }).catch(() => {});
    await page.waitForTimeout(300);
    expect(page.url().startsWith(`${BASE}/hr/payroll`)).toBe(false);
    console.log(`[P18-UI] EMPLOYEE redirected to ${page.url()}`);
  });
});
