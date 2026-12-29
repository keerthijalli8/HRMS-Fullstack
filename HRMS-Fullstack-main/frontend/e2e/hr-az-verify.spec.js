import { test, expect } from '@playwright/test';

const HR_ROUTES = [
  { key: 'dashboard', path: '/hr/dashboard', name: 'Overview' },
  { key: 'my-tasks', path: '/hr/my-tasks', name: 'My Tasks' },
  { key: 'employee-management', path: '/hr/employee-management', name: 'Employee Management' },
  { key: 'recruitment', path: '/hr/recruitment', name: 'Recruitment' },
  { key: 'offboarding', path: '/hr/offboarding', name: 'Offboarding' },
  { key: 'teams', path: '/hr/teams', name: 'Teams' },
  { key: 'attendance', path: '/hr/attendance', name: 'Attendance' },
  { key: 'shifts-roster', path: '/hr/shifts-roster', name: 'Shifts & Roster' },
  { key: 'leave', path: '/hr/leave', name: 'Leave Management' },
  { key: 'lop', path: '/hr/lop', name: 'LOP Management' },
  { key: 'payroll', path: '/hr/payroll', name: 'Payroll' },
  { key: 'benefits-allowances', path: '/hr/benefits-allowances', name: 'Benefits & Allowances' },
  { key: 'onboarding', path: '/hr/onboarding', name: 'Onboarding' },
  { key: 'performance', path: '/hr/performance', name: 'Performance' },
  { key: 'documents', path: '/hr/documents', name: 'Documents' },
  { key: 'reports', path: '/hr/reports', name: 'Reports & Analytics' },
  { key: 'approvals', path: '/hr/approvals', name: 'Approvals' },
  { key: 'announcements', path: '/hr/announcements', name: 'Announcements' },
  { key: 'notifications', path: '/hr/notifications', name: 'Notifications' },
  { key: 'hr-settings', path: '/hr/hr-settings', name: 'HR Settings' },
  { key: 'audit-logs', path: '/hr/audit-logs', name: 'Audit Logs' },
  { key: 'my-space', path: '/hr/my-space', name: 'My Space' },
  { key: 'meetings', path: '/hr/meetings', name: 'Meetings' },
  { key: 'support', path: '/hr/support', name: 'Help Tickets' },
  { key: 'timesheets', path: '/hr/timesheets', name: 'Timesheets' },
];

const BASE_URL = process.env.E2E_BASE_URL || 'http://localhost:5184';

test.describe('HR Dashboard A-Z Route & Control Verification', () => {
  test('all 25 canonical HR routes render with zero page errors and zero API 5xx', async ({ page }) => {
    test.setTimeout(180_000);
    const pageErrors = [];
    const api5xx = [];
    const api4xx = [];

    page.on('pageerror', (err) => pageErrors.push(`${page.url()}: ${err.message}`));
    page.on('response', (res) => {
      if (res.url().includes('/api/v1/')) {
        if (res.status() >= 500) api5xx.push(`${res.status()} ${res.url()}`);
        else if (res.status() >= 400 && !res.url().includes('/auth/login')) {
          api4xx.push(`${res.status()} ${res.url()}`);
        }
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
    await page.waitForLoadState('networkidle', { timeout: 10_000 }).catch(() => {});

    const report = [];
    for (const r of HR_ROUTES) {
      await page.goto(`${BASE_URL}${r.path}`, { waitUntil: 'domcontentloaded' });
      await page.waitForLoadState('networkidle', { timeout: 10_000 }).catch(() => {});
      await page.waitForFunction(
        () => (document.body.innerText || '').trim().length > 20,
        null,
        { timeout: 10_000 }
      ).catch(() => {});

      const counts = await page.evaluate(() => {
        const textLen = (document.body.innerText || '').trim().length;
        const buttons = document.querySelectorAll('main button').length;
        const inputs = document.querySelectorAll('main input, main select, main textarea').length;
        const links = document.querySelectorAll('main a').length;
        const notFound = (document.body.innerText || '').includes('Page Not Found');
        return { textLen, buttons, inputs, links, notFound };
      });

      report.push({ ...r, ...counts, url: page.url() });
      console.log(
        `[ROUTE] ${r.path.padEnd(26)} | btn=${String(counts.buttons).padStart(2)} | inp=${String(counts.inputs).padStart(2)} | txt=${String(counts.textLen).padStart(4)} | 404=${counts.notFound}`
      );
      if (counts.textLen <= 20) {
        console.log(`[EMPTY_DEBUG] ${r.path} url=${page.url()} pageErrors=${JSON.stringify(pageErrors)}`);
      }
      expect(counts.notFound, `${r.path} rendered Page Not Found`).toBe(false);
      expect(counts.textLen, `${r.path} rendered empty body`).toBeGreaterThan(20);
    }

    const totalButtons = report.reduce((s, x) => s + x.buttons, 0);
    const totalInputs = report.reduce((s, x) => s + x.inputs, 0);
    console.log(`[SUMMARY] Routes=${report.length}/25 | Total visible main buttons=${totalButtons} | Total inputs/selects/textareas=${totalInputs}`);
    console.log(`[ERRORS] pageErrors=${pageErrors.length} | api5xx=${api5xx.length} | api4xx=${api4xx.length}`);
    if (pageErrors.length) console.log('PAGE_ERRORS:', pageErrors);
    if (api5xx.length) console.log('API_5XX:', api5xx);
    if (api4xx.length) console.log('API_4XX:', api4xx);

    expect(pageErrors, 'Uncaught page errors found').toEqual([]);
    expect(api5xx, 'API 5xx errors found').toEqual([]);
  });
});
