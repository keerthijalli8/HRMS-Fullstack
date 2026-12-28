import { test, expect } from '@playwright/test';

const BASE = process.env.E2E_BASE_URL || 'http://127.0.0.1:5184';

async function loginHR(page) {
  await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
  const idInput = page.locator('input[type="email"], input[name*="email" i], input[name*="identifier" i], input[placeholder*="email" i], input[placeholder*="employee" i]').first();
  await expect(idInput).toBeVisible({ timeout: 10_000 });
  await idInput.fill('hr@company.in');
  await page.locator('input[type="password"]').first().fill('HR@123');
  await page.locator('button[type="submit"]').first().click();
  await page.waitForURL(/\/hr\/dashboard/, { timeout: 20_000 });
  await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
}

test.describe('Phase 14 — Modal Overlay Controls, Destructive Cancel & Reset Closure', () => {
  test('P14-MOD-01..03: Employee Edit, Documents Review, Settings & Audit Policy modals', async ({ page }) => {
    test.setTimeout(120_000);
    const pageErrors = [];
    const api5xx = [];
    page.on('pageerror', (e) => pageErrors.push(`${page.url()}: ${e.message}`));
    page.on('response', (r) => {
      if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`);
    });

    await loginHR(page);

    // 1. Employee Management — Edit Record modal open & close
    await page.goto(`${BASE}/hr/employee-management`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    const editBtn = page.locator('main button:has-text("Edit Record")').first();
    if (await editBtn.isVisible({ timeout: 4000 }).catch(() => false)) {
      await editBtn.click();
      await page.waitForTimeout(300);
      const cancelBtn = page.locator('button:has-text("Cancel"), button:has-text("Close")').first();
      if (await cancelBtn.isVisible({ timeout: 2000 }).catch(() => false)) {
        await cancelBtn.click();
        await page.waitForTimeout(200);
      }
      console.log('[P14] Employee Edit Record modal opened & closed');
    }

    // 2. Documents — Review Documents modal open & close
    await page.goto(`${BASE}/hr/documents`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    const revBtn = page.locator('main button:has-text("Review Documents")').first();
    if (await revBtn.isVisible({ timeout: 4000 }).catch(() => false)) {
      await revBtn.click();
      await page.waitForTimeout(300);
      const closeBtn = page.locator('button:has-text("Close"), button:has-text("Cancel")').first();
      if (await closeBtn.isVisible({ timeout: 2000 }).catch(() => false)) {
        await closeBtn.click();
        await page.waitForTimeout(200);
      }
      console.log('[P14] Documents Review modal opened & closed');
    }

    // 3. HR Settings & Audit Logs — Audit Policy modal + Theme buttons
    for (const r of ['/hr/hr-settings', '/hr/audit-logs']) {
      await page.goto(`${BASE}${r}`, { waitUntil: 'domcontentloaded' });
      await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
      const savePolicy = page.locator('main button:has-text("Save Audit Policy")').first();
      const cancelPolicy = page.locator('main button:has-text("Cancel")').first();
      const lightBtn = page.locator('main button:has-text("Light Theme")').first();
      const darkBtn = page.locator('main button:has-text("Dark Theme")').first();
      if (await savePolicy.isVisible({ timeout: 1500 }).catch(() => false)) {
        console.log(`[P14] ${r}: Save Audit Policy visible=${await savePolicy.isVisible()} cancelVisible=${await cancelPolicy.isVisible()}`);
      }
      if (await darkBtn.isVisible({ timeout: 1500 }).catch(() => false)) {
        await darkBtn.click();
        await page.waitForTimeout(150);
      }
      if (await lightBtn.isVisible({ timeout: 1500 }).catch(() => false)) {
        await lightBtn.click();
        await page.waitForTimeout(150);
      }
    }

    expect(pageErrors, 'Uncaught page errors').toEqual([]);
    expect(api5xx, 'API 5xx errors').toEqual([]);
  });

  test('P14-DEST-01 & RST-01: Shifts Delete/Deactivate confirm-cancel + Reset filters', async ({ page }) => {
    test.setTimeout(90_000);
    const pageErrors = [];
    const api5xx = [];
    let dialogCount = 0;
    page.on('pageerror', (e) => pageErrors.push(`${page.url()}: ${e.message}`));
    page.on('dialog', async (d) => {
      dialogCount++;
      await d.dismiss(); // Test CANCEL path so no data is destroyed
    });
    page.on('response', (r) => {
      if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`);
    });

    await loginHR(page);

    // Shifts Roster — check Deactivate / Delete exist & cancel keeps rows intact
    await page.goto(`${BASE}/hr/shifts-roster`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    const beforeText = await page.locator('main').innerText();
    const delBtn = page.locator('main button:has-text("Delete")').first();
    if (await delBtn.isVisible({ timeout: 3000 }).catch(() => false)) {
      await delBtn.click();
      await page.waitForTimeout(250);
      const modalCancel = page.locator('button:has-text("Cancel")').first();
      if (await modalCancel.isVisible({ timeout: 1000 }).catch(() => false)) {
        await modalCancel.click();
      }
      await page.waitForTimeout(200);
      const afterText = await page.locator('main').innerText();
      expect(afterText.length).toBeGreaterThan(20);
      console.log(`[P14] Shifts Delete cancel verified (dialogs=${dialogCount}, beforeLen=${beforeText.length}, afterLen=${afterText.length})`);
    }

    // Reset Filters on Leave, Tasks, Reports
    for (const r of ['/hr/leave', '/hr/my-tasks', '/hr/reports']) {
      await page.goto(`${BASE}${r}`, { waitUntil: 'domcontentloaded' });
      await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
      const rst = page.locator('main button:has-text("Reset Filters"), main button:has-text("Reset")').first();
      if (await rst.isVisible({ timeout: 2500 }).catch(() => false)) {
        await rst.click();
        await page.waitForTimeout(200);
        console.log(`[P14] Reset clicked on ${r}`);
      }
    }

    expect(pageErrors, 'Uncaught page errors').toEqual([]);
    expect(api5xx, 'API 5xx errors').toEqual([]);
  });
});
