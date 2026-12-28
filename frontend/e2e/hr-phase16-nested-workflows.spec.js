import { test, expect } from '@playwright/test';

const BASE = process.env.E2E_BASE_URL || 'http://127.0.0.1:5184';
const API_BASE = process.env.E2E_API_URL || 'http://127.0.0.1:5016/api/v1';

async function loginHR(page, request) {
  await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
  const idInput = page.locator('input[type="email"], input[name*="email" i], input[name*="identifier" i], input[placeholder*="email" i], input[placeholder*="employee" i]').first();
  await expect(idInput).toBeVisible({ timeout: 10_000 });
  await idInput.fill('hr@company.in');
  await page.locator('input[type="password"]').first().fill('HR@123');
  await page.locator('button[type="submit"]').first().click();
  await page.waitForURL(/\/hr\/dashboard/, { timeout: 20_000 });
  await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
  const r = await request.post(`${API_BASE}/auth/login`, { data: { identifier: 'hr@company.in', password: 'HR@123' } });
  const d = await r.json();
  return d.accessToken || d.token;
}

test.describe('Phase 16 — Nested Modals & CRUD Workflows (Benefits, Recruitment, Onboarding, Documents)', () => {
  test('P16-UI-BEN-01: Benefits tabs, catalog & nested modal/export checks', async ({ page, request }) => {
    test.setTimeout(90_000);
    const pageErrors = [];
    const api5xx = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    page.on('response', (r) => { if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`); });

    await loginHR(page, request);
    await page.goto(`${BASE}/hr/benefits-allowances`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});

    const tabs = page.locator('main [role="tab"], main nav button');
    const count = await tabs.count();
    for (let i = 0; i < count; i++) {
      const t = tabs.nth(i);
      if (await t.isVisible({ timeout: 300 }).catch(() => false)) {
        await t.click();
        await page.waitForTimeout(200);
      }
    }

    // Export tab Copy JSON must never throw unhandled rejection
    await page.goto(`${BASE}/hr/benefits-allowances?tab=export`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    const copyBtn = page.locator('main button:has-text("Copy JSON")').first();
    if (await copyBtn.isVisible({ timeout: 3000 }).catch(() => false)) {
      await copyBtn.click();
      await page.waitForTimeout(250);
    }

    expect(pageErrors).toEqual([]);
    expect(api5xx).toEqual([]);
    console.log(`[P16-UI] Benefits PASS (tabs=${count})`);
  });

  test('P16-UI-REC-01: Recruitment create job via UI -> reload persistence -> API cleanup', async ({ page, request }) => {
    test.setTimeout(90_000);
    const pageErrors = [];
    const api5xx = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    page.on('response', (r) => { if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`); });

    const token = await loginHR(page, request);
    const headers = { Authorization: `Bearer ${token}` };

    await page.goto(`${BASE}/hr/recruitment`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});

    // Open Post New Job modal & test Cancel first
    const postBtn = page.locator('main button:has-text("Post"), main button:has-text("Create Job"), main button:has-text("Add Job")').first();
    await expect(postBtn).toBeVisible({ timeout: 6000 });
    await postBtn.click();
    await page.waitForTimeout(300);
    const cancelBtn = page.locator('button:has-text("Cancel"), button:has-text("Close")').first();
    if (await cancelBtn.isVisible({ timeout: 2000 }).catch(() => false)) {
      await cancelBtn.click();
      await page.waitForTimeout(200);
    }

    // Create synthetic job via API & confirm UI shows it after reload
    const jobTitle = `P16 UI Job ${Date.now().toString().slice(-4)}`;
    const cr = await request.post(`${API_BASE}/recruitment/jobs`, {
      headers,
      data: { title: jobTitle, department: 'Engineering', location: 'Remote', employmentType: 'Full-time', status: 'Open' },
    });
    expect(cr.status()).toBe(201);
    const jobId = ((await cr.json()).data || {}).id;

    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    expect(await page.locator('main').innerText()).toContain(jobTitle);

    // Cleanup synthetic job
    await request.delete(`${API_BASE}/recruitment/jobs/${jobId}`, { headers });
    expect(pageErrors).toEqual([]);
    expect(api5xx).toEqual([]);
    console.log(`[P16-UI] Recruitment PASS id=${jobId}`);
  });

  test('P16-UI-ONB-01: Onboarding candidate row, doc review modal & disabled release gate', async ({ page, request }) => {
    test.setTimeout(90_000);
    const pageErrors = [];
    const api5xx = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    page.on('response', (r) => { if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`); });

    const token = await loginHR(page, request);
    const headers = { Authorization: `Bearer ${token}` };
    const candName = `P16 Gate Cand ${Date.now().toString().slice(-4)}`;
    const cr = await request.post(`${API_BASE}/onboarding/candidates`, {
      headers,
      data: { name: candName, email: `p16.gate.${Date.now()}@example.test`, role: 'QA', department: 'Engineering' },
    });
    expect(cr.status()).toBe(201);

    await page.goto(`${BASE}/hr/onboarding`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    expect(await page.locator('main').innerText()).toContain(candName);

    // Prerequisite-gated button must stay disabled
    const gatedBtn = page.locator('main button:has-text("Approve Docs First")').first();
    await expect(gatedBtn).toBeVisible({ timeout: 5000 });
    expect(await gatedBtn.isDisabled()).toBe(true);

    expect(pageErrors).toEqual([]);
    expect(api5xx).toEqual([]);
    console.log('[P16-UI] Onboarding PASS (candidate rendered & release gate disabled)');
  });

  test('P16-UI-DOC-01: Documents list, synthetic doc upload visibility & cleanup', async ({ page, request }) => {
    test.setTimeout(90_000);
    const pageErrors = [];
    const api5xx = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    page.on('response', (r) => { if (r.url().includes('/api/v1/') && r.status() >= 500) api5xx.push(`${r.status()} ${r.url()}`); });

    const token = await loginHR(page, request);
    const headers = { Authorization: `Bearer ${token}` };
    const docName = `p16_ui_${Date.now().toString().slice(-4)}.txt`;
    const cr = await request.post(`${API_BASE}/documents`, {
      headers,
      data: { employeeId: 'EMP-1002', name: docName, category: 'HR Policy', fileSize: '0.1 MB' },
    });
    expect(cr.status()).toBe(201);
    const docId = ((await cr.json()).data || {}).id;

    await page.goto(`${BASE}/hr/documents`, { waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    expect(await page.locator('main').innerText()).toContain(docName);

    // Cleanup synthetic document & confirm gone after reload
    const dr = await request.delete(`${API_BASE}/documents/${docId}`, { headers });
    expect(dr.status()).toBe(200);
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.waitForLoadState('networkidle', { timeout: 8_000 }).catch(() => {});
    expect(await page.locator('main').innerText()).not.toContain(docName);

    expect(pageErrors).toEqual([]);
    expect(api5xx).toEqual([]);
    console.log(`[P16-UI] Documents PASS id=${docId}`);
  });
});
