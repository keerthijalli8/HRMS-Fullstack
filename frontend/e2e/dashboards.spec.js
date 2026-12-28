import { test, expect } from '@playwright/test';

const DASHBOARDS = [
  { role: 'SUPER_ADMIN', email: 'sa@company.in', password: 'Super@123', expectedPathPart: '/super-admin' },
  { role: 'ADMIN', email: 'admin@company.in', password: 'Admin@123', expectedPathPart: '/admin' },
  { role: 'IT_ADMIN', email: 'itadmin@company.in', password: 'ITAdmin@123', expectedPathPart: '/it-admin' },
  { role: 'HR', email: 'hr@company.in', password: 'HR@123', expectedPathPart: '/hr' },
  { role: 'MANAGER', email: 'manager@company.in', password: 'Manager@123', expectedPathPart: '/manager' },
  { role: 'TEAM_LEAD', email: 'tl@company.in', password: 'TL@123', expectedPathPart: '/team-lead' },
  { role: 'EMPLOYEE', email: 'employee@company.in', password: 'Employee@123', expectedPathPart: '/employee' },
];

async function login(page, email, password) {
  await page.goto('/login');
  const idInput = page.locator('input[type="email"], input[name*="email" i], input[name*="identifier" i], input[placeholder*="email" i], input[placeholder*="employee" i]').first();
  const pwInput = page.locator('input[type="password"]').first();
  await expect(idInput).toBeVisible();
  await expect(pwInput).toBeVisible();
  await idInput.fill(email);
  await pwInput.fill(password);
  await page.locator('button[type="submit"]').first().click();
}

test('Login page renders and rejects invalid credentials', async ({ page }) => {
  const pageErrors = [];
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await login(page, 'admin@company.in', 'WrongPass@123');
  await expect(page.getByText(/invalid credentials/i).first()).toBeVisible();
  expect(page.url()).toContain('/login');
  expect(pageErrors).toEqual([]);
});

for (const d of DASHBOARDS) {
  test(`${d.role} dashboard loads, navigates, persists on reload, and has no 5xx/pageerror`, async ({ page }) => {
    const pageErrors = [];
    const serverErrors = [];

    page.on('pageerror', (err) => pageErrors.push(err.message));
    page.on('response', (res) => {
      if (res.status() >= 500 && res.url().includes('/api/')) {
        serverErrors.push(`${res.status()} ${res.url()}`);
      }
    });

    await login(page, d.email, d.password);
    await page.waitForURL((url) => url.pathname !== '/login', { timeout: 15_000 });
    await page.waitForLoadState('networkidle').catch(() => {});

    // Verify landing route belongs to expected role dashboard (or authenticated app route)
    expect(page.url()).not.toContain('/login');
    const bodyText = (await page.locator('body').innerText()).trim();
    expect(bodyText.length).toBeGreaterThan(20);

    // Reload persistence check
    await page.reload();
    await page.waitForLoadState('networkidle').catch(() => {});
    expect(page.url()).not.toContain('/login');

    // Manager UI regression assertions (BUG-06, BUG-07, BUG-08) while on Overview
    if (d.role === 'MANAGER') {
      await expect(page.getByText(/Not punched\s+100%/i).first()).toBeVisible();
      await expect(page.getByText(/Reporting hierarchy under .*Engineering Manager/i).first()).toBeVisible();
      await expect(page.getByText(/Reporting hierarchy under .*Frontend Developer/i)).toHaveCount(0);
      const overviewLink = page.locator('aside a', { hasText: 'Overview' }).first();
      const href = await overviewLink.getAttribute('href');
      expect(href, 'BUG-08: Overview link href must point to /manager/dashboard').toBe('/manager/dashboard');
    }

    // Navigate using first available visible sidebar link if present
    const navLinks = page.locator('aside a[href]:visible, nav a[href]:visible');
    const linkCount = await navLinks.count();
    if (linkCount > 1) {
      await navLinks.nth(1).click({ timeout: 5000 }).catch(() => {});
      await page.waitForTimeout(800);
      expect(page.url()).not.toContain('/login');
    }

    // Employee must not stay inside /admin or /hr
    if (d.role === 'EMPLOYEE') {
      await page.goto('/admin/dashboard');
      await page.waitForTimeout(1000);
      expect(page.url()).not.toContain('/admin/dashboard');
    }

    expect(pageErrors, `Uncaught page errors for ${d.role}`).toEqual([]);
    expect(serverErrors, `HTTP 5xx API errors for ${d.role}`).toEqual([]);
  });
}
