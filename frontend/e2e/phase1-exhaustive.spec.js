import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

test.use({ trace: 'off', video: 'off', screenshot: 'only-on-failure' });

const BASE = 'http://127.0.0.1:5184';
const INVENTORY_OUT = path.resolve(
  'C:/Users/DURGA/.gemini/antigravity/brain/66dbbce2-fbe9-4063-9c86-b08b6e7ec1a1/scratch/phase1_inventory.json'
);

const DASHBOARDS = [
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
      '/admin/departments/add',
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
      '/manager/team',
      '/manager/attendance',
      '/manager/leave',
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

async function loginUI(page, email, password) {
  await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
  const idInput = page.locator('input[type="email"], input[name*="email" i], input[name*="identifier" i], input[placeholder*="email" i], input[placeholder*="employee" i]').first();
  const pwInput = page.locator('input[type="password"]').first();
  await expect(idInput).toBeVisible({ timeout: 10_000 });
  await idInput.fill(email);
  await pwInput.fill(password);
  await page.locator('button[type="submit"]').first().click();
  await page.waitForURL((url) => url.pathname !== '/login', { timeout: 15_000 });
  await page.waitForLoadState('networkidle').catch(() => {});
}

// Wait for lazy React chunks and at least some interactive element inside the page.
async function waitForPageReady(page) {
  await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
  await page.waitForFunction(
    () => {
      const textLen = (document.body?.innerText || '').trim().length;
      const ctrlLen = document.querySelectorAll('button, a[href], input, select, [role="tab"]').length;
      return textLen > 40 && ctrlLen > 2;
    },
    null,
    { timeout: 10_000 }
  ).catch(() => {});
  await page.waitForTimeout(300);
}

async function enumerateVisibleControls(page) {
  return page.evaluate(() => {
    const isVis = (el) => {
      const r = el.getBoundingClientRect();
      const s = window.getComputedStyle(el);
      return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
    };
    const count = (sel) => Array.from(document.querySelectorAll(sel)).filter(isVis).length;
    const buttons = Array.from(document.querySelectorAll('button'))
      .filter(isVis)
      .map((b) => (b.innerText || b.getAttribute('aria-label') || b.getAttribute('title') || '').trim().slice(0, 40))
      .filter(Boolean);
    return {
      buttons: count('button'),
      links: count('a[href]'),
      inputs: count('input:not([type="checkbox"]):not([type="radio"]):not([type="file"])'),
      checkboxes: count('input[type="checkbox"], input[type="radio"], [role="switch"]'),
      files: count('input[type="file"]'),
      selects: count('select'),
      tabs: count('[role="tab"]'),
      textareas: count('textarea'),
      sampleButtons: [...new Set(buttons)].slice(0, 10),
    };
  });
}

async function exerciseSafeControls(page) {
  let tabs = 0;
  let searches = 0;
  let selects = 0;
  let filters = 0;

  const tabEls = page.locator('[role="tab"]:visible');
  const tabN = await tabEls.count();
  for (let i = 0; i < Math.min(tabN, 6); i++) {
    if (await tabEls.nth(i).isEnabled().catch(() => false)) {
      await tabEls.nth(i).click({ timeout: 2000 }).catch(() => {});
      tabs++;
    }
  }

  const searchEls = page.locator('input[type="search"]:visible, input[placeholder*="search" i]:visible');
  const sN = await searchEls.count();
  for (let i = 0; i < Math.min(sN, 3); i++) {
    const el = searchEls.nth(i);
    if (await el.isEditable().catch(() => false)) {
      await el.fill('qa').catch(() => {});
      await el.fill('').catch(() => {});
      searches++;
    }
  }

  const selEls = page.locator('select:visible');
  const selN = await selEls.count();
  for (let i = 0; i < Math.min(selN, 4); i++) {
    const el = selEls.nth(i);
    const optN = await el.locator('option').count().catch(() => 0);
    if (optN > 1 && (await el.isEnabled().catch(() => false))) {
      const orig = await el.inputValue().catch(() => '');
      await el.selectOption({ index: 1 }).catch(() => {});
      await el.selectOption(orig).catch(() => {});
      selects++;
    }
  }

  const filterBtns = page.locator('button:visible').filter({ hasText: /^(All|Active|Pending|Approved|Rejected|Refresh|Reset|Clear)$/i });
  const fN = await filterBtns.count();
  for (let i = 0; i < Math.min(fN, 4); i++) {
    if (await filterBtns.nth(i).isEnabled().catch(() => false)) {
      await filterBtns.nth(i).click({ timeout: 2000 }).catch(() => {});
      filters++;
    }
  }
  return { tabs, searches, selects, filters };
}

const collected = {};

test.afterAll(() => {
  fs.mkdirSync(path.dirname(INVENTORY_OUT), { recursive: true });
  fs.writeFileSync(INVENTORY_OUT, JSON.stringify(collected, null, 2));
});

for (const d of DASHBOARDS) {
  test(`P1-${d.role}: wait for lazy render, inventory & exercise controls across ${d.routes.length} routes`, async ({ page }) => {
    const pageErrors = [];
    const serverErrors = [];
    page.on('pageerror', (e) => pageErrors.push(`${page.url()} -> ${e.message}`));
    page.on('response', (res) => {
      if (res.status() >= 500 && res.url().includes('/api/')) {
        serverErrors.push(`${res.status()} ${res.url()}`);
      }
    });

    await loginUI(page, d.email, d.password);
    collected[d.role] = { routes: {}, pageErrors: [], serverErrors: [] };

    for (const r of d.routes) {
      await page.goto(`${BASE}${r}`, { waitUntil: 'domcontentloaded' });
      await waitForPageReady(page);
      const inv = await enumerateVisibleControls(page);
      const tested = await exerciseSafeControls(page);
      collected[d.role].routes[r] = { inv, tested };
      console.log(`[P1] ${d.role} ${r} | vis(b=${inv.buttons},l=${inv.links},i=${inv.inputs},s=${inv.selects},t=${inv.tabs},cb=${inv.checkboxes},f=${inv.files}) | act(t=${tested.tabs},sr=${tested.searches},s=${tested.selects},btn=${tested.filters})`);
    }

    collected[d.role].pageErrors = pageErrors;
    collected[d.role].serverErrors = serverErrors;
    expect(pageErrors, `${d.role} uncaught page errors`).toEqual([]);
    expect(serverErrors, `${d.role} API 5xx errors`).toEqual([]);
  });
}

test('P1-WORKFLOW-DEPT-CANCEL: Cancel on Add Department does not save to DB', async ({ page }) => {
  const posts = [];
  page.on('response', (res) => {
    if (res.url().includes('/api/v1/departments') && res.request().method() === 'POST') posts.push(res.status());
  });
  await loginUI(page, 'admin@company.in', 'Admin@123');
  await page.goto(`${BASE}/admin/departments/add`, { waitUntil: 'domcontentloaded' });
  await waitForPageReady(page);
  await page.getByRole('button', { name: /Create New Department/i }).click();
  await page.locator('input[name="name"]').fill('Should Not Save');
  await page.locator('input[name="code"]').fill('SNS-00');
  await page.locator('input[name="location"]').fill('Nowhere');
  await page.getByRole('button', { name: /Cancel/i }).click();
  await page.waitForTimeout(300);
  expect(posts).toEqual([]);
});

test('P1-WORKFLOW-DEPT-CREATE-DUP: Validation, POST 201, reload persist, duplicate 400 error UI', async ({ page }) => {
  await loginUI(page, 'admin@company.in', 'Admin@123');
  await page.goto(`${BASE}/admin/departments/add`, { waitUntil: 'domcontentloaded' });
  await waitForPageReady(page);
  await page.getByRole('button', { name: /Create New Department/i }).click();

  // Required validation
  await page.getByRole('button', { name: /Save Department/i }).click();
  await expect(page.getByText('Department name is required.')).toBeVisible();

  // Create synthetic department
  const name = 'P1 Synthetic QA';
  const code = 'P1QA';
  await page.locator('input[name="name"]').fill(name);
  await page.locator('input[name="code"]').fill(code);
  await page.locator('input[name="location"]').fill('Hyderabad');
  const p1 = page.waitForResponse((r) => r.url().includes('/api/v1/departments') && r.request().method() === 'POST');
  await page.getByRole('button', { name: /Save Department/i }).click();
  expect([200, 201]).toContain((await p1).status());

  await page.waitForURL((u) => u.pathname === '/admin/departments', { timeout: 10_000 });
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByText(name).first()).toBeVisible();

  // Duplicate check (BUG-09)
  await page.goto(`${BASE}/admin/departments/add`, { waitUntil: 'domcontentloaded' });
  await waitForPageReady(page);
  await page.getByRole('button', { name: /Create New Department/i }).click();
  await page.locator('input[name="name"]').fill(name);
  await page.locator('input[name="code"]').fill(code);
  await page.locator('input[name="location"]').fill('Hyderabad');
  const p2 = page.waitForResponse((r) => r.url().includes('/api/v1/departments') && r.request().method() === 'POST');
  await page.getByRole('button', { name: /Save Department/i }).click();
  expect([400, 409]).toContain((await p2).status());
  expect(page.url()).toContain('/admin/departments/add');
  await expect(page.getByRole('alert')).toBeVisible();
  await expect(page.locator('input[name="name"]')).toHaveValue(name);
  await expect(page.getByRole('button', { name: /Save Department/i })).toBeEnabled();
});

test('P1-WORKFLOW-RBAC: Cross-role API denials across all restricted endpoints', async ({ page }) => {
  await loginUI(page, 'employee@company.in', 'Employee@123');
  const empTok = await page.evaluate(() => localStorage.getItem('hrms_face_jwt'));

  const empMatrix = [
    ['/api/v1/it/software', 403],
    ['/api/v1/payroll/runs', 403],
    ['/api/v1/platform/modules', 403],
    ['/api/v1/platform/plans', 403],
    ['/api/v1/platform/licenses', 403],
    ['/api/v1/audit-logs', 403],
    ['/api/v1/audit-logs/organization', 403],
    ['/api/v1/leaves/DOES-NOT-EXIST', 404],
    ['/api/v1/tasks/DOES-NOT-EXIST', 404],
  ];
  for (const [p, expected] of empMatrix) {
    const st = await page.evaluate(async ({ base, p, t }) => (await fetch(`${base}${p}`, { headers: { Authorization: `Bearer ${t}` } })).status, { base: BASE, p, t: empTok });
    expect(st, `EMPLOYEE GET ${p}`).toBe(expected);
  }
});
