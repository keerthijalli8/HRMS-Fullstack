import { test, expect } from '@playwright/test';

const BASE = process.env.E2E_BASE_URL || 'http://localhost:5174';

const ROLES = [
  { role: 'ADMIN', email: 'admin@company.in', pass: 'Admin@123', expectedPath: '/admin/dashboard' },
  { role: 'IT_ADMIN', email: 'itadmin@company.in', pass: 'ITAdmin@123', expectedPath: '/it-admin/dashboard' },
  { role: 'HR', email: 'hr@company.in', pass: 'HR@123', expectedPath: '/hr/dashboard' },
  { role: 'MANAGER', email: 'manager@company.in', pass: 'Manager@123', expectedPath: '/manager/dashboard' },
  { role: 'TEAM_LEAD', email: 'tl@company.in', pass: 'TL@123', expectedPath: '/team-lead/dashboard' },
  { role: 'EMPLOYEE', email: 'employee@company.in', pass: 'Employee@123', expectedPath: '/employee/dashboard' },
];

test.describe('First-click login regression (all roles)', () => {
  for (const acct of ROLES) {
    test(`${acct.role} logs in on first click without keeping login form visible`, async ({ page }) => {
      const loginRequests = [];
      const pageErrors = [];
      page.on('request', (req) => {
        if (req.url().includes('/api/v1/auth/login') && req.method() === 'POST') {
          loginRequests.push(req.url());
        }
      });
      page.on('pageerror', (err) => pageErrors.push(err.message));

      await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
      await page.fill('#workEmail', acct.email);
      await page.fill('input[type="password"]', acct.pass);

      // Single click only
      await page.locator('button[type="submit"]').click();

      // Must leave /login AND unmount the login form immediately (no stale Sign in form at dashboard URL)
      await page.waitForURL((u) => u.pathname.startsWith(acct.expectedPath), { timeout: 20_000 });
      await expect(page.locator('#workEmail')).toHaveCount(0, { timeout: 5_000 });
      expect(loginRequests).toHaveLength(1);
      expect(pageErrors).toEqual([]);
    });
  }

  test('Invalid credentials stay on /login and do not show Welcome back', async ({ page }) => {
    await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
    await page.fill('#workEmail', 'employee@company.in');
    await page.fill('input[type="password"]', 'WrongPass@999');
    await page.locator('button[type="submit"]').click();

    await expect(page.locator('[role="alert"]')).toBeVisible({ timeout: 10_000 });
    expect(page.url()).toContain('/login');
    expect(await page.locator('body').innerText()).not.toContain('Welcome back');
    await expect(page.locator('button[type="submit"]')).toBeEnabled();
  });
});
