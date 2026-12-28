import { test, expect } from '@playwright/test';

const BASE = process.env.E2E_BASE_URL || 'http://127.0.0.1:5184';

async function loginAs(page, email, password) {
  await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
  const idInput = page.locator('input[type="email"], input[name*="email" i], input[name*="identifier" i], input[placeholder*="email" i], input[placeholder*="employee" i]').first();
  const pwInput = page.locator('input[type="password"]').first();
  await expect(idInput).toBeVisible({ timeout: 10_000 });
  await idInput.fill(email);
  await pwInput.fill(password);
  await page.locator('button[type="submit"]').first().click();
  await page.waitForURL((u) => !u.pathname.includes('/login'), { timeout: 20_000 });
  await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
}

test.describe('Phase 13 — HR Dashboard Complete Functional & Regression Suite', () => {
  test('P13-E2E-01: Auth guard redirects & invalid login rejected', async ({ page }) => {
    await page.goto(`${BASE}/hr/dashboard`, { waitUntil: 'domcontentloaded' });
    await page.waitForURL((u) => u.pathname.includes('/login'), { timeout: 10_000 });

    const idInput = page.locator('input[type="email"], input[name*="email" i], input[placeholder*="email" i], input[placeholder*="employee" i]').first();
    await idInput.fill('hr@company.in');
    await page.locator('input[type="password"]').first().fill('WrongPass@999');
    const respP = page.waitForResponse((r) => r.url().includes('/api/v1/auth/login'));
    await page.locator('button[type="submit"]').first().click();
    const resp = await respP;
    expect(resp.status()).toBe(401);
    expect(page.url()).toContain('/login');
  });

  test('P13-E2E-02: HR Employee search + Leave Calendar + Reports + Benefits regressions', async ({ page }) => {
    test.setTimeout(120_000);
    const pageErrors = [];
    const api5xx = [];
    const dialogs = [];
    page.on('pageerror', (e) => pageErrors.push(`${page.url()}: ${e.message}`));
    page.on('dialog', async (d) => { dialogs.push(d.message()); await d.dismiss(); });
    page.on('response', (r) => {
      if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`);
    });

    await loginAs(page, 'hr@company.in', 'HR@123');
    expect(page.url()).toContain('/hr/dashboard');

    // Employee Management search
    await page.goto(`${BASE}/hr/employee-management`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    const search = page.locator('main input[placeholder*="search" i]').first();
    if (await search.isVisible({ timeout: 3000 }).catch(() => false)) {
      await search.fill('NO_SUCH_EMP_P13_999');
      await page.waitForTimeout(300);
      await search.fill('');
      await page.waitForTimeout(300);
    }

    // Leave Calendar — HR-DEF-02 regression (no hardcoded fake names + real nav to shifts-roster)
    await page.goto(`${BASE}/hr/leave`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    const leaveText = await page.locator('main').innerText();
    expect(leaveText).not.toContain('Rohan Sharma (Tech Lead)');
    expect(leaveText).not.toContain('Deepa Nair (DevOps)');
    const shiftBtn = page.locator('main button:has-text("View Shift Details")').first();
    if (await shiftBtn.isVisible({ timeout: 3000 }).catch(() => false)) {
      await shiftBtn.click();
      await page.waitForURL(/\/hr\/shifts-roster/, { timeout: 8_000 });
    }

    // Reports — HR-DEF-05 regression (no null toLocaleString crash)
    await page.goto(`${BASE}/hr/reports`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    const customTab = page.locator('main button:has-text("Custom"), main button:has-text("Builder")').first();
    if (await customTab.isVisible({ timeout: 3000 }).catch(() => false)) {
      await customTab.click();
      await page.waitForTimeout(400);
    }

    // Benefits Export — HR-DEF-06 regression (Copy JSON handles denied clipboard honestly)
    await page.goto(`${BASE}/hr/benefits-allowances?tab=export`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    const copyBtn = page.locator('main button:has-text("Copy JSON")').first();
    if (await copyBtn.isVisible({ timeout: 3000 }).catch(() => false)) {
      await copyBtn.click();
      await page.waitForTimeout(300);
    }

    expect(pageErrors, 'Uncaught page errors').toEqual([]);
    expect(api5xx, 'API 5xx errors').toEqual([]);
    expect(dialogs, 'Unexpected alert/confirm dialogs').toEqual([]);
  });

  test('P13-E2E-03: Reveal & verify tabs across multi-tab HR pages', async ({ page }) => {
    test.setTimeout(120_000);
    const pageErrors = [];
    const api5xx = [];
    page.on('pageerror', (e) => pageErrors.push(`${page.url()}: ${e.message}`));
    page.on('response', (r) => {
      if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`);
    });

    await loginAs(page, 'hr@company.in', 'HR@123');
    const multiTabRoutes = [
      '/hr/attendance',
      '/hr/leave',
      '/hr/benefits-allowances',
      '/hr/reports',
      '/hr/payroll',
      '/hr/hr-settings',
      '/hr/audit-logs',
    ];
    let tabsClicked = 0;
    for (const route of multiTabRoutes) {
      await page.goto(`${BASE}${route}`, { waitUntil: 'domcontentloaded' });
      await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
      const tabs = page.locator('main [role="tab"], main nav button');
      const n = Math.min(await tabs.count(), 12);
      for (let i = 0; i < n; i++) {
        const t = tabs.nth(i);
        if (await t.isVisible({ timeout: 300 }).catch(() => false)) {
          await t.click({ timeout: 2000 }).catch(() => {});
          await page.waitForTimeout(200);
          tabsClicked++;
        }
      }
      console.log(`[TABS] ${route} | clicked=${n}`);
    }
    console.log(`[P13_TABS_TOTAL] ${tabsClicked}`);
    expect(pageErrors, 'Page errors while switching HR tabs').toEqual([]);
    expect(api5xx, 'API 5xx while switching HR tabs').toEqual([]);
  });

  test('P13-E2E-04: Employee role blocked from direct HR routes', async ({ page }) => {
    await loginAs(page, 'employee@company.in', 'Employee@123');
    for (const restricted of ['/hr/payroll', '/hr/employee-management', '/hr/hr-settings']) {
      await page.goto(`${BASE}${restricted}`, { waitUntil: 'domcontentloaded' });
      await page.waitForLoadState('networkidle', { timeout: 6_000 }).catch(() => {});
      await page.waitForTimeout(300);
      expect(page.url().startsWith(`${BASE}${restricted}`), `EMPLOYEE should not access ${restricted}`).toBe(false);
    }
  });
});
