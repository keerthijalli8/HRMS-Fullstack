import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const HR_ROUTES = [
  '/hr/dashboard',
  '/hr/my-tasks',
  '/hr/employee-management',
  '/hr/recruitment',
  '/hr/offboarding',
  '/hr/teams',
  '/hr/attendance',
  '/hr/shifts-roster',
  '/hr/leave',
  '/hr/lop',
  '/hr/payroll',
  '/hr/benefits-allowances',
  '/hr/onboarding',
  '/hr/performance',
  '/hr/documents',
  '/hr/reports',
  '/hr/approvals',
  '/hr/announcements',
  '/hr/notifications',
  '/hr/hr-settings',
  '/hr/audit-logs',
  '/hr/my-space',
  '/hr/meetings',
  '/hr/support',
  '/hr/timesheets',
];

const BASE_URL = process.env.E2E_BASE_URL || 'http://127.0.0.1:5184';
const DESTRUCTIVE_RE = /\b(delete|remove|terminate|deactivate|logout|sign out|revoke|purge|archive|reject|reset|clear all|approve|confirm|disburse|finalize|lock|submit payroll|punch|check[- ]?(in|out))\b/i;

test.describe('Phase 12 — Exhaustive HR Button Click-Through Verification', () => {
  test('exercise every safe visible button across all 25 HR routes', async ({ page }) => {
    test.setTimeout(300_000);
    const pageErrors = [];
    const api5xx = [];
    const dialogs = [];

    page.on('pageerror', (err) => pageErrors.push(`${page.url()}: ${err.message}`));
    page.on('dialog', async (d) => {
      dialogs.push(`${page.url()} [${d.type()}]: ${d.message()}`);
      await d.dismiss();
    });
    page.on('response', (res) => {
      if (res.url().includes('/api/v1/') && res.status() >= 500) {
        api5xx.push(`${res.status()} ${res.url()}`);
      }
    });

    // Login as HR
    await page.goto(`${BASE_URL}/login`, { waitUntil: 'domcontentloaded' });
    const idInput = page.locator('input[type="email"], input[name*="email" i], input[name*="identifier" i], input[placeholder*="email" i], input[placeholder*="employee" i]').first();
    const pwInput = page.locator('input[type="password"]').first();
    await expect(idInput).toBeVisible({ timeout: 10_000 });
    await idInput.fill('hr@company.in');
    await pwInput.fill('HR@123');
    await page.locator('button[type="submit"]').first().click();
    await page.waitForURL(/\/hr\/dashboard/, { timeout: 20_000 });

    const matrix = [];
    let totalDiscovered = 0;
    let totalClicked = 0;
    let totalSkippedDestructive = 0;
    let totalSkippedDisabled = 0;
    let totalSkippedHidden = 0;
    let totalFailed = 0;

    for (const route of HR_ROUTES) {
      await page.goto(`${BASE_URL}${route}`, { waitUntil: 'domcontentloaded' });
      await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
      await page.waitForFunction(
        () => (document.body.innerText || '').trim().length > 20,
        null,
        { timeout: 10_000 }
      ).catch(() => {});

      const btnCount = await page.locator('main button').count();
      let routeClicked = 0;
      let routeDestructive = 0;
      let routeDisabled = 0;
      let routeHidden = 0;
      let routeFailed = 0;
      const routeItems = [];

      // Cap per-route iterations to discovered count so dynamically rendered modal buttons don't loop infinitely
      for (let i = 0; i < btnCount; i++) {
        // Ensure we're still on the HR route
        if (!page.url().includes('/hr/')) {
          await page.goto(`${BASE_URL}${route}`, { waitUntil: 'domcontentloaded' });
          await page.waitForLoadState('networkidle', { timeout: 5_000 }).catch(() => {});
        }

        const btn = page.locator('main button').nth(i);
        const exists = await btn.count().catch(() => 0);
        if (!exists) { routeHidden++; continue; }

        const visible = await btn.isVisible({ timeout: 400 }).catch(() => false);
        if (!visible) { routeHidden++; continue; }

        const disabled = await btn.isDisabled({ timeout: 400 }).catch(() => true);
        if (disabled) { routeDisabled++; continue; }

        const label = ((await btn.innerText().catch(() => '')) || (await btn.getAttribute('aria-label').catch(() => '')) || (await btn.getAttribute('title').catch(() => '')) || `btn#${i}`).replace(/\s+/g, ' ').trim().slice(0, 50);

        if (DESTRUCTIVE_RE.test(label)) {
          routeDestructive++;
          routeItems.push({ label, status: 'SKIPPED_DESTRUCTIVE' });
          continue;
        }

        try {
          await btn.scrollIntoViewIfNeeded({ timeout: 1500 }).catch(() => {});
          await btn.click({ timeout: 2000, noWaitAfter: true });
          await page.waitForTimeout(120);
          // Dismiss any modal/dialog opened
          const closeBtn = page.locator('button[aria-label="Close" i], [role="dialog"] button:has-text("Cancel"), [role="dialog"] button:has-text("Close")').first();
          if (await closeBtn.isVisible({ timeout: 150 }).catch(() => false)) {
            await closeBtn.click({ timeout: 1000 }).catch(() => {});
          } else {
            await page.keyboard.press('Escape').catch(() => {});
          }
          routeClicked++;
          routeItems.push({ label, status: 'PASS' });
        } catch (err) {
          routeFailed++;
          routeItems.push({ label, status: 'FAIL', error: String(err.message || err).slice(0, 120) });
        }
      }

      totalDiscovered += btnCount;
      totalClicked += routeClicked;
      totalSkippedDestructive += routeDestructive;
      totalSkippedDisabled += routeDisabled;
      totalSkippedHidden += routeHidden;
      totalFailed += routeFailed;

      matrix.push({ route, discovered: btnCount, clicked: routeClicked, skippedDestructive: routeDestructive, skippedDisabled: routeDisabled, skippedHidden: routeHidden, failed: routeFailed, items: routeItems });
      console.log(`[BTN] ${route.padEnd(25)} | disc=${String(btnCount).padStart(2)} | pass=${String(routeClicked).padStart(2)} | skipD=${String(routeDestructive).padStart(2)} | dis=${String(routeDisabled).padStart(2)} | fail=${routeFailed}`);
    }

    const summary = {
      routesTested: HR_ROUTES.length,
      totalDiscovered,
      totalClicked,
      totalSkippedDestructive,
      totalSkippedDisabled,
      totalSkippedHidden,
      totalFailed,
      pageErrors: pageErrors.length,
      api5xx: api5xx.length,
      dialogsTriggered: dialogs.length,
    };
    console.log('[PHASE12_SUMMARY]', JSON.stringify(summary));
    if (dialogs.length) console.log('[DIALOGS]', dialogs);
    if (pageErrors.length) console.log('[PAGE_ERRORS]', pageErrors);
    if (api5xx.length) console.log('[API_5XX]', api5xx);

    const outFile = 'C:\\Users\\DURGA\\.gemini\\antigravity\\brain\\66dbbce2-fbe9-4063-9c86-b08b6e7ec1a1\\scratch\\hr_phase12_button_matrix.json';
    fs.writeFileSync(outFile, JSON.stringify({ summary, matrix, pageErrors, api5xx, dialogs }, null, 2));

    expect(pageErrors, 'Uncaught page errors during button click-through').toEqual([]);
    expect(api5xx, 'API 5xx errors during button click-through').toEqual([]);
    expect(dialogs, 'Unexpected browser alert()/confirm() dialogs triggered').toEqual([]);
  });
});
