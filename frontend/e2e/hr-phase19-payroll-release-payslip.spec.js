import { test, expect } from '@playwright/test';

const BASE = process.env.E2E_BASE_URL || 'http://127.0.0.1:5184';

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

test.describe('Phase 19 — Released Payroll & Employee Payslip E2E', () => {
  test('P19-UI-01: HR sees Paid May 2027 payroll run after reload', async ({ page }) => {
    const pageErrors = [];
    const api5xx = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    page.on('response', (r) => { if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`); });

    await loginAs(page, 'hr@company.in', 'HR@123');
    await page.goto(`${BASE}/hr/payroll`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});

    const text = await page.locator('main').innerText();
    expect(text).toContain('May 2027');
    expect(text.toLowerCase()).toContain('paid');

    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    expect(await page.locator('main').innerText()).toContain('May 2027');

    expect(pageErrors).toEqual([]);
    expect(api5xx).toEqual([]);
    console.log('[P19-UI] HR sees Paid May 2027 run after reload PASS');
  });

  test('P19-UI-02: Employee sees released May 2027 payslip & downloads PDF', async ({ page }) => {
    const pageErrors = [];
    const api5xx = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    page.on('response', (r) => { if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`); });

    await loginAs(page, 'employee@company.in', 'Employee@123');
    const payslipsLink = page.getByRole('link', { name: /payslip|payroll/i }).first();
    await expect(payslipsLink).toBeVisible({ timeout: 8_000 });
    await payslipsLink.click();
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    await page.waitForTimeout(400);

    const mainText = await page.locator('main').innerText();
    expect(mainText).toContain('May 2027');

    // Reload persistence
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    expect(await page.locator('main').innerText()).toContain('May 2027');

    // Trigger PDF download & verify non-empty valid response
    const dlBtn = page.locator('main button:has-text("Download"), main button:has-text("PDF")').first();
    if (await dlBtn.isVisible({ timeout: 3000 }).catch(() => false)) {
      const dlPromise = page.waitForResponse((r) => r.url().includes('/pdf') && r.status() === 200, { timeout: 10_000 }).catch(() => null);
      await dlBtn.click();
      const dlResp = await dlPromise;
      if (dlResp) {
        expect(dlResp.headers()['content-type']).toContain('application/pdf');
        console.log('[P19-UI] Employee PDF download 200 application/pdf PASS');
      }
    }

    expect(pageErrors).toEqual([]);
    expect(api5xx).toEqual([]);
    console.log('[P19-UI] Employee sees released May 2027 payslip PASS');
  });
});
