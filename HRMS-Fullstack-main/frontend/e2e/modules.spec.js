import { test, expect } from '@playwright/test';

const MODULE_SUITES = [
  {
    role: 'SUPER_ADMIN',
    email: 'sa@company.in',
    password: 'Super@123',
    routes: [
      '/super-admin/dashboard',
      '/super-admin/tenants',
      '/super-admin/subscriptions',
      '/super-admin/plans',
      '/super-admin/billing',
      '/super-admin/modules',
      '/super-admin/security-audit-logs',
      '/super-admin/support',
      '/super-admin/settings',
    ],
  },
  {
    role: 'ADMIN',
    email: 'admin@company.in',
    password: 'Admin@123',
    routes: [
      '/admin/dashboard',
      '/admin/employees',
      '/admin/departments',
      '/admin/attendance',
      '/admin/leave',
      '/admin/payroll',
      '/admin/shifts',
      '/admin/meetings',
      '/admin/support',
      '/admin/settings',
    ],
  },
  {
    role: 'IT_ADMIN',
    email: 'itadmin@company.in',
    password: 'ITAdmin@123',
    routes: [
      '/it-admin/dashboard',
      '/it-admin/inventory',
      '/it-admin/hardware-software',
      '/it-admin/accounts',
      '/it-admin/support',
      '/it-admin/reports',
    ],
  },
  {
    role: 'HR',
    email: 'hr@company.in',
    password: 'HR@123',
    routes: [
      '/hr/dashboard',
      '/hr/employees',
      '/hr/attendance',
      '/hr/leave',
      '/hr/holidays',
      '/hr/payroll',
      '/hr/recruitment',
      '/hr/onboarding',
      '/hr/shifts',
    ],
  },
  {
    role: 'MANAGER',
    email: 'manager@company.in',
    password: 'Manager@123',
    routes: [
      '/manager/dashboard',
      '/manager/attendance',
      '/manager/leave',
      '/manager/holidays',
      '/manager/team',
      '/manager/shifts',
      '/manager/projects',
      '/manager/tasks',
      '/manager/performance',
      '/manager/payslips',
      '/manager/reports',
      '/manager/settings',
    ],
  },
  {
    role: 'TEAM_LEAD',
    email: 'tl@company.in',
    password: 'TL@123',
    routes: [
      '/team-lead/dashboard',
      '/team-lead/team',
      '/team-lead/attendance',
      '/team-lead/leave',
      '/team-lead/tasks',
      '/team-lead/performance',
      '/team-lead/projects',
      '/team-lead/holidays',
      '/team-lead/my-payslip',
    ],
  },
  {
    role: 'EMPLOYEE',
    email: 'employee@company.in',
    password: 'Employee@123',
    routes: [
      '/employee/dashboard',
      '/employee/attendance',
      '/employee/leave',
      '/employee/tasks',
      '/employee/holidays',
      '/employee/payroll',
      '/employee/documents',
      '/employee/profile',
      '/employee/notifications',
      '/employee/settings',
    ],
  },
];

async function login(page, email, password) {
  await page.goto('/login');
  const idInput = page.locator('input[type="email"], input[name*="email" i], input[name*="identifier" i], input[placeholder*="email" i], input[placeholder*="employee" i]').first();
  const pwInput = page.locator('input[type="password"]').first();
  await expect(idInput).toBeVisible();
  await idInput.fill(email);
  await pwInput.fill(password);
  await page.locator('button[type="submit"]').first().click();
  await page.waitForURL((url) => url.pathname !== '/login', { timeout: 15_000 });
}

for (const suite of MODULE_SUITES) {
  test(`${suite.role}: crawl ${suite.routes.length} module routes`, async ({ page }) => {
    const pageErrors = [];
    const serverErrors = [];
    page.on('pageerror', (err) => pageErrors.push(`${page.url()} -> ${err.message}`));
    page.on('response', (res) => {
      if (res.status() >= 500 && res.url().includes('/api/')) {
        serverErrors.push(`${res.status()} ${res.url()}`);
      }
    });

    await login(page, suite.email, suite.password);

    for (const route of suite.routes) {
      await page.goto(route, { waitUntil: 'domcontentloaded' });
      await page.waitForTimeout(700);
      const text = (await page.locator('body').innerText()).trim();
      expect(text.length, `${suite.role} route ${route} rendered empty body`).toBeGreaterThan(10);
      expect(page.url(), `${suite.role} route ${route} bounced to /login`).not.toContain('/login');
    }

    expect(pageErrors, `${suite.role} uncaught page errors`).toEqual([]);
    expect(serverErrors, `${suite.role} API 5xx errors`).toEqual([]);
  });
}
