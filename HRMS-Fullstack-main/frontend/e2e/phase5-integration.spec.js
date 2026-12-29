import { test, expect } from '@playwright/test';

test.use({ trace: 'off', video: 'off', screenshot: 'only-on-failure' });

const BASE = 'http://127.0.0.1:5184';

async function loginUI(page, email, password) {
  await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
  const idInput = page.locator('input[type="email"], input[name*="email" i], input[name*="identifier" i], input[placeholder*="email" i], input[placeholder*="employee" i]').first();
  const pwInput = page.locator('input[type="password"]').first();
  await expect(idInput).toBeVisible({ timeout: 10_000 });
  await idInput.fill(email);
  await pwInput.fill(password);
  await page.locator('button[type="submit"]').first().click();
  await page.waitForURL((url) => url.pathname !== '/login', { timeout: 15_000 });
  await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
}

async function apiFetch(page, method, path, body = null) {
  return page.evaluate(async ({ base, method, path, body }) => {
    const token = localStorage.getItem('hrms_face_jwt');
    const headers = { Accept: 'application/json' };
    if (token) headers.Authorization = `Bearer ${token}`;
    const opts = { method, headers };
    if (body !== null) {
      headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const r = await fetch(`${base}${path}`, opts);
    let data = null;
    try { data = await r.json(); } catch { data = null; }
    return { status: r.status, data };
  }, { base: BASE, method, path, body });
}

test('P5-AUTH-01: Invalid credentials rejected & protected route redirects unauthenticated users', async ({ page }) => {
  await page.goto(`${BASE}/hr/dashboard`, { waitUntil: 'domcontentloaded' });
  await page.waitForURL((u) => u.pathname.includes('/login'), { timeout: 10_000 });

  const idInput = page.locator('input[type="email"], input[name*="email" i], input[placeholder*="email" i], input[placeholder*="employee" i]').first();
  const pwInput = page.locator('input[type="password"]').first();
  await idInput.fill('hr@company.in');
  await pwInput.fill('InvalidPass@999');
  const respP = page.waitForResponse((r) => r.url().includes('/api/v1/auth/login'));
  await page.locator('button[type="submit"]').first().click();
  expect((await respP).status()).toBe(401);
  await expect(page.getByText(/invalid credentials/i).first()).toBeVisible();
});

const AUTH_ROLES = [
  ['HR', 'hr@company.in', 'HR@123', '/hr'],
  ['Employee', 'employee@company.in', 'Employee@123', '/employee'],
  ['Manager', 'manager@company.in', 'Manager@123', '/manager'],
  ['Team Lead', 'tl@company.in', 'TL@123', '/team-lead'],
  ['Admin', 'admin@company.in', 'Admin@123', '/admin'],
];

for (const [label, email, pwd, prefix] of AUTH_ROLES) {
  test(`P5-AUTH-02 [${label}]: login redirects to ${prefix} dashboard`, async ({ page }) => {
    test.setTimeout(20_000);
    await loginUI(page, email, pwd);
    const actualUrl = page.url();
    console.log(`[P5-AUTH-02] ${label} -> ${new URL(actualUrl).pathname}`);
    expect(actualUrl).toContain(prefix);
  });
}

test('P5-PAYROLL-01: Salary structure, run creation, missing attendance gate, duplicate 409, RBAC', async ({ page }) => {
  const pageErrors = [];
  const serverErrors = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  page.on('response', (res) => { if (res.status() >= 500 && res.url().includes('/api/')) serverErrors.push(`${res.status()} ${res.url()}`); });

  await loginUI(page, 'hr@company.in', 'HR@123');
  await page.goto(`${BASE}/hr/payroll`, { waitUntil: 'domcontentloaded' });
  await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});

  // Create salary structure for EMP-1002
  const sal = await apiFetch(page, 'POST', '/api/v1/payroll/salary-structures', {
    employeeId: 'EMP-1002',
    department: 'Engineering',
    location: 'Hyderabad',
    grade: 'L2',
    effectiveFrom: '2027-01-01',
    annualCtc: 720000,
  });
  expect([200, 201]).toContain(sal.status);

  // Create payroll run for July 2027 (no attendance -> MUST gate confirmation!)
  const run = await apiFetch(page, 'POST', '/api/v1/payroll/runs', { payPeriod: 'July 2027' });
  expect([200, 201]).toContain(run.status);
  const runId = run.data?.id || run.data?.data?.id;
  expect(runId).toBeTruthy();

  const detail = await apiFetch(page, 'GET', `/api/v1/payroll/runs/${runId}`);
  expect(detail.status).toBe(200);
  expect(detail.data.data.validationStatus).toBe('Attendance Validation Pending');
  expect(detail.data.data.totalsAreProvisional).toBe(true);
  expect(detail.data.data.canConfirm).toBe(false);

  // Duplicate payroll run blocked with 409
  const dup = await apiFetch(page, 'POST', '/api/v1/payroll/runs', { payPeriod: 'July 2027' });
  expect(dup.status).toBe(409);

  // Verify payroll history lists the persisted run
  const list = await apiFetch(page, 'GET', '/api/v1/payroll/runs');
  expect(list.status).toBe(200);
  expect(list.data.count).toBeGreaterThanOrEqual(1);

  expect(pageErrors).toEqual([]);
  expect(serverErrors).toEqual([]);
});

test('P5-ATT-01: Punch-in (201), duplicate punch-in (409), break start/end, punch-out, history', async ({ page }) => {
  await loginUI(page, 'employee@company.in', 'Employee@123');
  await page.goto(`${BASE}/employee/attendance`, { waitUntil: 'domcontentloaded' });
  await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});

  const p1 = await apiFetch(page, 'POST', '/api/v1/attendance/punch-in', { workDate: '2027-07-05', workMode: 'remote' });
  expect(p1.status).toBe(201);

  const p2 = await apiFetch(page, 'POST', '/api/v1/attendance/punch-in', { workDate: '2027-07-05', workMode: 'office' });
  expect(p2.status).toBe(409);
  expect(p2.data?.code).toBe('ALREADY_PUNCHED_IN');

  const bs = await apiFetch(page, 'POST', '/api/v1/attendance/break-start', { workDate: '2027-07-05' });
  expect([200, 201]).toContain(bs.status);

  const be = await apiFetch(page, 'POST', '/api/v1/attendance/break-end', { workDate: '2027-07-05' });
  expect(be.status).toBe(200);

  const po = await apiFetch(page, 'POST', '/api/v1/attendance/punch-out', { workDate: '2027-07-05' });
  expect(po.status).toBe(200);

  const hist = await apiFetch(page, 'GET', '/api/v1/attendance');
  expect(hist.status).toBe(200);
  expect(hist.data.count).toBeGreaterThanOrEqual(1);
});

test('P5-SEARCH-01: Employee search API across name, ID, email, department, designation, empty, no-match', async ({ page }) => {
  await loginUI(page, 'hr@company.in', 'HR@123');
  await page.goto(`${BASE}/hr/employees`, { waitUntil: 'domcontentloaded' });
  await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});

  const full = await apiFetch(page, 'GET', '/api/v1/employees?search=');
  expect(full.status).toBe(200);
  expect(full.data.count).toBeGreaterThanOrEqual(1);

  const byName = await apiFetch(page, 'GET', '/api/v1/employees?search=Arjun');
  expect(byName.status).toBe(200);
  expect(byName.data.count).toBeGreaterThanOrEqual(1);
  expect(byName.data.data.every((e) => JSON.stringify(e).toLowerCase().includes('arjun'))).toBe(true);

  const byId = await apiFetch(page, 'GET', '/api/v1/employees?search=EMP-1002');
  expect(byId.status).toBe(200);
  expect(byId.data.count).toBe(1);

  const byEmail = await apiFetch(page, 'GET', '/api/v1/employees?search=arjun.rao%40company.in');
  expect(byEmail.status).toBe(200);
  expect(byEmail.data.count).toBe(1);

  const byDept = await apiFetch(page, 'GET', '/api/v1/employees?search=Engineering');
  expect(byDept.status).toBe(200);
  expect(byDept.data.count).toBeGreaterThanOrEqual(1);

  const byDesig = await apiFetch(page, 'GET', '/api/v1/employees?search=Frontend');
  expect(byDesig.status).toBe(200);
  expect(byDesig.data.count).toBeGreaterThanOrEqual(1);

  const none = await apiFetch(page, 'GET', '/api/v1/employees?search=NoSuchEmployeeXYZ999');
  expect(none.status).toBe(200);
  expect(none.data.count).toBe(0);
});

test('P5-RBAC-01: Cross-role API denials & UI route protection', async ({ page }) => {
  await loginUI(page, 'employee@company.in', 'Employee@123');
  for (const restricted of ['/api/v1/it/software', '/api/v1/payroll/runs', '/api/v1/platform/modules', '/api/v1/platform/plans', '/api/v1/audit-logs']) {
    const res = await apiFetch(page, 'GET', restricted);
    expect(res.status, `EMPLOYEE GET ${restricted}`).toBe(403);
  }
  await page.goto(`${BASE}/hr/employees`, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(600);
  expect(page.url()).not.toContain('/hr/employees');
});
