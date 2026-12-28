import { test, expect } from '@playwright/test';

const BASE = 'http://127.0.0.1:5184';

async function loginUI(page, email, password) {
  await page.goto(`${BASE}/login`);
  const idInput = page.locator('input[type="email"], input[name*="email" i], input[name*="identifier" i], input[placeholder*="email" i], input[placeholder*="employee" i]').first();
  const pwInput = page.locator('input[type="password"]').first();
  await expect(idInput).toBeVisible();
  await idInput.fill(email);
  await pwInput.fill(password);
  await page.locator('button[type="submit"]').first().click();
  await page.waitForURL((url) => url.pathname !== '/login', { timeout: 15_000 });
  await page.waitForLoadState('networkidle').catch(() => {});
}

// Safely exercise visible non-destructive interactive controls on a page and return counts.
async function exerciseVisibleControls(page, label) {
  let tabsClicked = 0;
  let inputsTested = 0;
  let selectsTested = 0;
  let buttonsClicked = 0;

  // Click visible tabs (up to 6)
  const tabs = page.locator('[role="tab"]:visible');
  const tabCount = await tabs.count();
  for (let i = 0; i < Math.min(tabCount, 6); i++) {
    await tabs.nth(i).click({ timeout: 2000 }).catch(() => {});
    await page.waitForTimeout(120);
    tabsClicked++;
  }

  // Test visible search/filter text inputs (non-password, non-file, non-hidden)
  const searches = page.locator('input[type="search"]:visible, input[placeholder*="search" i]:visible');
  const sCount = await searches.count();
  for (let i = 0; i < Math.min(sCount, 3); i++) {
    const el = searches.nth(i);
    if (await el.isEditable().catch(() => false)) {
      await el.fill('test').catch(() => {});
      await page.waitForTimeout(150);
      await el.fill('').catch(() => {});
      inputsTested++;
    }
  }

  // Test visible filter selects (cycle to option 1 if available, then back to 0)
  const selects = page.locator('select:visible');
  const selCount = await selects.count();
  for (let i = 0; i < Math.min(selCount, 3); i++) {
    const el = selects.nth(i);
    const optCount = await el.locator('option').count().catch(() => 0);
    if (optCount > 1 && await el.isEnabled().catch(() => false)) {
      const orig = await el.inputValue().catch(() => '');
      await el.selectOption({ index: 1 }).catch(() => {});
      await page.waitForTimeout(120);
      await el.selectOption(orig).catch(() => {});
      selectsTested++;
    }
  }

  // Click safe non-destructive action buttons (Filter, Refresh, Export/Download excluded to avoid file dialogs, Delete/Logout excluded)
  const safeBtns = page.locator('button:visible').filter({ hasText: /^(Refresh|Reset|Clear|Close|All|Active|Pending|Approved|View)$/i });
  const bCount = await safeBtns.count();
  for (let i = 0; i < Math.min(bCount, 4); i++) {
    await safeBtns.nth(i).click({ timeout: 2000 }).catch(() => {});
    await page.waitForTimeout(120);
    buttonsClicked++;
  }

  const totalVisible = {
    buttons: await page.locator('button:visible').count(),
    inputs: await page.locator('input:visible').count(),
    selects: await page.locator('select:visible').count(),
    tabs: tabCount,
  };
  console.log(`[CTRL] ${label} | tested(tabs=${tabsClicked},search=${inputsTested},select=${selectsTested},btn=${buttonsClicked}) | visible=${JSON.stringify(totalVisible)}`);
  return { tabsClicked, inputsTested, selectsTested, buttonsClicked, totalVisible };
}

test('DEEP-01: ADMIN Departments — required validation, create POST, table & reload persistence, duplicate test', async ({ page }) => {
  const apiCalls = [];
  const pageErrors = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  page.on('response', (res) => {
    if (res.url().includes('/api/v1/departments') && res.request().method() === 'POST') {
      apiCalls.push({ method: 'POST', status: res.status(), url: res.url() });
    }
  });

  await loginUI(page, 'admin@company.in', 'Admin@123');
  await page.goto(`${BASE}/admin/departments/add`);
  await page.waitForLoadState('networkidle').catch(() => {});

  // Step 1: Click "Create New Department" choice card
  await page.getByRole('button', { name: /Create New Department/i }).click();
  await expect(page.locator('input[name="name"]')).toBeVisible();

  // Step 2: Required field validation on empty submit
  await page.getByRole('button', { name: /Save Department/i }).click();
  await expect(page.getByText('Department name is required.')).toBeVisible();
  await expect(page.getByText('Department code is required.')).toBeVisible();
  await expect(page.getByText('Location is required.')).toBeVisible();
  expect(apiCalls.length).toBe(0);

  // Step 3: Enter valid unique department and submit
  const deptName = 'Deep QA Dept';
  const deptCode = 'DQA-99';
  await page.locator('input[name="name"]').fill(deptName);
  await page.locator('input[name="code"]').fill(deptCode);
  await page.locator('input[name="location"]').fill('Hyderabad');
  await page.locator('textarea[name="description"]').fill('Automated deep interactive QA department');
  const createRespPromise = page.waitForResponse(
    (res) => res.url().includes('/api/v1/departments') && res.request().method() === 'POST',
    { timeout: 10_000 }
  );
  await page.getByRole('button', { name: /Save Department/i }).click();
  const createResp = await createRespPromise;
  expect([200, 201]).toContain(createResp.status());

  await page.waitForURL((u) => u.pathname === '/admin/departments', { timeout: 10_000 });
  await expect(page.getByText(deptName).first()).toBeVisible();

  // Step 4: Reload and verify persistence
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByText(deptName).first()).toBeVisible();

  // Step 5: Test Department status filter dropdown & safe controls
  await exerciseVisibleControls(page, 'ADMIN /departments');

  // Step 6: Duplicate department submission check (BUG-09 regression)
  const dupBefore = apiCalls.length;
  await page.goto(`${BASE}/admin/departments/add`, { waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: /Create New Department/i }).click();
  await page.locator('input[name="name"]').fill(deptName);
  await page.locator('input[name="code"]').fill(deptCode);
  await page.locator('input[name="location"]').fill('Hyderabad');
  const dupRespPromise = page.waitForResponse(
    (res) => res.url().includes('/api/v1/departments') && res.request().method() === 'POST',
    { timeout: 10_000 }
  );
  await page.getByRole('button', { name: /Save Department/i }).click();
  const dupResp = await dupRespPromise;
  expect([400, 409]).toContain(dupResp.status());

  // Stay on /admin/departments/add, display error alert, preserve form values, re-enable submit
  expect(page.url()).toContain('/admin/departments/add');
  await expect(page.getByRole('alert')).toBeVisible();
  await expect(page.locator('input[name="name"]')).toHaveValue(deptName);
  await expect(page.locator('input[name="code"]')).toHaveValue(deptCode);
  await expect(page.getByRole('button', { name: /Save Department/i })).toBeEnabled();
  expect(apiCalls.slice(dupBefore).length).toBe(1);
});

test('DEEP-02: SUPER_ADMIN modules interactive control sweep', async ({ page }) => {
  const serverErrors = [];
  const pageErrors = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  page.on('response', (res) => { if (res.status() >= 500 && res.url().includes('/api/')) serverErrors.push(`${res.status()} ${res.url()}`); });

  await loginUI(page, 'sa@company.in', 'Super@123');
  for (const r of ['/super-admin/dashboard', '/super-admin/tenants', '/super-admin/plans', '/super-admin/modules', '/super-admin/billing', '/super-admin/support', '/super-admin/settings']) {
    await page.goto(`${BASE}${r}`, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(500);
    await exerciseVisibleControls(page, `SA ${r}`);
  }
  expect(serverErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test('DEEP-03: ADMIN modules interactive control sweep', async ({ page }) => {
  const serverErrors = [];
  const pageErrors = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  page.on('response', (res) => { if (res.status() >= 500 && res.url().includes('/api/')) serverErrors.push(`${res.status()} ${res.url()}`); });

  await loginUI(page, 'admin@company.in', 'Admin@123');
  for (const r of ['/admin/dashboard', '/admin/employees', '/admin/attendance', '/admin/leave', '/admin/payroll', '/admin/shifts', '/admin/meetings', '/admin/support', '/admin/settings']) {
    await page.goto(`${BASE}${r}`, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(500);
    await exerciseVisibleControls(page, `ADM ${r}`);
  }
  expect(serverErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test('DEEP-04: IT_ADMIN modules interactive control sweep', async ({ page }) => {
  const serverErrors = [];
  const pageErrors = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  page.on('response', (res) => { if (res.status() >= 500 && res.url().includes('/api/')) serverErrors.push(`${res.status()} ${res.url()}`); });

  await loginUI(page, 'itadmin@company.in', 'ITAdmin@123');
  for (const r of ['/it-admin/dashboard', '/it-admin/inventory', '/it-admin/hardware-software', '/it-admin/accounts', '/it-admin/support', '/it-admin/reports']) {
    await page.goto(`${BASE}${r}`, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(500);
    await exerciseVisibleControls(page, `IT ${r}`);
  }
  expect(serverErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test('DEEP-05: HR modules interactive control sweep', async ({ page }) => {
  const serverErrors = [];
  const pageErrors = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  page.on('response', (res) => { if (res.status() >= 500 && res.url().includes('/api/')) serverErrors.push(`${res.status()} ${res.url()}`); });

  await loginUI(page, 'hr@company.in', 'HR@123');
  for (const r of ['/hr/dashboard', '/hr/employees', '/hr/attendance', '/hr/leave', '/hr/holidays', '/hr/payroll', '/hr/recruitment', '/hr/onboarding', '/hr/shifts']) {
    await page.goto(`${BASE}${r}`, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(500);
    await exerciseVisibleControls(page, `HR ${r}`);
  }
  expect(serverErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test('DEEP-06: MANAGER modules interactive control sweep', async ({ page }) => {
  const serverErrors = [];
  const pageErrors = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  page.on('response', (res) => { if (res.status() >= 500 && res.url().includes('/api/')) serverErrors.push(`${res.status()} ${res.url()}`); });

  await loginUI(page, 'manager@company.in', 'Manager@123');
  for (const r of ['/manager/dashboard', '/manager/team', '/manager/leave', '/manager/projects', '/manager/tasks', '/manager/performance', '/manager/payslips', '/manager/reports', '/manager/settings']) {
    await page.goto(`${BASE}${r}`, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(500);
    await exerciseVisibleControls(page, `MGR ${r}`);
  }
  expect(serverErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test('DEEP-07: TEAM_LEAD modules interactive control sweep', async ({ page }) => {
  const serverErrors = [];
  const pageErrors = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  page.on('response', (res) => { if (res.status() >= 500 && res.url().includes('/api/')) serverErrors.push(`${res.status()} ${res.url()}`); });

  await loginUI(page, 'tl@company.in', 'TL@123');
  for (const r of ['/team-lead/dashboard', '/team-lead/team', '/team-lead/attendance', '/team-lead/leave', '/team-lead/tasks', '/team-lead/performance', '/team-lead/projects', '/team-lead/holidays', '/team-lead/my-payslip']) {
    await page.goto(`${BASE}${r}`, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(500);
    await exerciseVisibleControls(page, `TL ${r}`);
  }
  expect(serverErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test('DEEP-08: EMPLOYEE modules interactive control sweep', async ({ page }) => {
  const serverErrors = [];
  const pageErrors = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  page.on('response', (res) => { if (res.status() >= 500 && res.url().includes('/api/')) serverErrors.push(`${res.status()} ${res.url()}`); });

  await loginUI(page, 'employee@company.in', 'Employee@123');
  for (const r of ['/employee/dashboard', '/employee/attendance', '/employee/leave', '/employee/tasks', '/employee/holidays', '/employee/payroll', '/employee/documents', '/employee/profile', '/employee/notifications', '/employee/settings']) {
    await page.goto(`${BASE}${r}`, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(500);
    await exerciseVisibleControls(page, `EMP ${r}`);
  }
  expect(serverErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});
