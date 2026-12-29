// src/services/pgStateSync.js
import { API_BASE, buildHeaders, getStoredToken } from '../api/client.js';

// The only browser-saved settings that are shared through the server. Everything else, sign-in
// tokens and copies of server data included, stays in this browser.
// backend/app/services/shared_state.py decides who may read and change each one.
const SHARED_KEYS = new Set([
  'hrms-leave-policies',
  'hrms-hr-configuration',
  'hrms-attendance-settings',
  'hrms_work_mode_settings_v1',
  'hrms_company_config_v1',
  'hrms_statutory_filed_v1',
  'hrms_registered_users',
  'nexora_candidates',
  'nexora_jobs',
  'nexora_offer_letters',
  'nexora_offer_signatory',
  'hrms-integration-metadata',
  'hrms-integration-logs',
  'hrms-integration-webhooks',
  'technomold_it_admin_v2_role_profiles',
  'technomold_it_admin_v2_custody_history',
  'technomold_it_admin_v2_access_matrix',
  'technomold_it_admin_v2_access_requests',
  'technomold_it_admin_v2_mfa_policies',
  'technomold_it_admin_v2_maintenance_schedules',
  'technomold_it_admin_v2_lost_stolen_assets',
  'technomold_it_admin_v2_ticket_feedback',
  'technomold_it_admin_v2_scheduled_reports',
  'hrms.superadmin.billing.invoices.v1',
  'hrms.superadmin.billing.credits.v1',
  'hrms.superadmin.billing.history.v1',
  'hrms.superadmin.modules.v2',
  'hrms.superadmin.module.history.v2',
  'hrms.superadmin.plans.history.v1',
  'hrms.superadmin.activation.history.v1',
  'superAdminBillingActivity',
  'superAdminModuleActivity',
  'superAdminPlanActivity',
  'superAdminTenantActivationActivity',
  'hrms-admin-notification-state',
  'hrms_employee_settings',
  'hrms_settings',
  'technomold_teamlead_settings',
]);

let installed = false;
let isHydrating = false;
let flushTimer = null;
let authInvalidated = false;
let lastStateFlushAt = 0;
const pendingUpserts = new Map();
const pendingDeletes = new Set();

export function wasRecentStateFlush(windowMs = 3000) {
  return Date.now() - lastStateFlushAt < windowMs;
}

export function runWithoutStateSync(fn) {
  const prev = isHydrating;
  isHydrating = true;
  try {
    return fn();
  } finally {
    isHydrating = prev;
  }
}

if (typeof window !== 'undefined') {
  window.addEventListener('hrms:auth-error', () => {
    authInvalidated = true;
    pendingUpserts.clear();
    pendingDeletes.clear();
    if (flushTimer) {
      clearTimeout(flushTimer);
      flushTimer = null;
    }
  });
  window.addEventListener('hrms:auth-changed', (evt) => {
    if (evt?.detail?.employeeId) {
      authInvalidated = false;
    }
  });
}

function isSyncableKey(key) {
  return SHARED_KEYS.has(key);
}

function hasRealBackendSession() {
  if (authInvalidated) return false;
  const token = getStoredToken();
  return Boolean(token && !token.startsWith('hrms-test-only:'));
}

export async function flushPendingStateWrites({ keepalive = false } = {}) {
  if (flushTimer) {
    clearTimeout(flushTimer);
    flushTimer = null;
  }

  if (!hasRealBackendSession()) {
    pendingUpserts.clear();
    pendingDeletes.clear();
    return;
  }

  const entries = Object.fromEntries(pendingUpserts.entries());
  const deletes = Array.from(pendingDeletes.values());
  pendingUpserts.clear();
  pendingDeletes.clear();

  const keysToUpsert = Object.keys(entries);
  if (keysToUpsert.length > 0) {
    try {
      lastStateFlushAt = Date.now();
      const headers = await buildHeaders({ 'Content-Type': 'application/json' }, true);
      await fetch(`${API_BASE}/state/bulk`, {
        method: 'POST',
        headers,
        body: JSON.stringify({ entries }),
        keepalive
      });
      lastStateFlushAt = Date.now();
    } catch (err) {
      console.warn('Failed to sync dashboard state batch to PostgreSQL:', err);
    }
  }

  for (const key of deletes) {
    try {
      const headers = await buildHeaders({}, true);
      await fetch(`${API_BASE}/state/${encodeURIComponent(key)}`, {
        method: 'DELETE',
        headers,
        keepalive
      });
    } catch (err) {
      console.warn(`Failed to delete dashboard key "${key}" in PostgreSQL:`, err);
    }
  }
}

function scheduleFlush() {
  if (flushTimer) {
    clearTimeout(flushTimer);
  }
  flushTimer = setTimeout(() => {
    flushPendingStateWrites();
  }, 150);
}

export async function hydrateDashboardStateFromServer() {
  if (typeof window === 'undefined' || !hasRealBackendSession()) {
    return false;
  }

  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timeoutId = controller ? setTimeout(() => controller.abort(), 4000) : null;
  try {
    const headers = await buildHeaders({}, true);
    const res = await fetch(`${API_BASE}/state`, {
      method: 'GET',
      headers,
      signal: controller ? controller.signal : undefined
    });

    if (!res.ok) {
      return false;
    }

    const json = await res.json();
    const entries = json?.data;
    if (!entries || typeof entries !== 'object') {
      return false;
    }

    isHydrating = true;
    const changedKeys = [];
    try {
      for (const [key, value] of Object.entries(entries)) {
        if (isSyncableKey(key) && typeof value === 'string') {
          const prev = window.localStorage.getItem(key);
          if (prev !== value) {
            window.localStorage.setItem(key, value);
            changedKeys.push(key);
          }
        }
      }
    } finally {
      isHydrating = false;
    }

    if (changedKeys.length > 0) {
      window.dispatchEvent(
        new CustomEvent('hrms:state-hydrated', {
          detail: { count: Object.keys(entries).length, changedKeys }
        })
      );
    }
    return true;
  } catch (err) {
    console.warn('Unable to hydrate dashboard state from PostgreSQL:', err);
    return false;
  } finally {
    if (timeoutId) clearTimeout(timeoutId);
  }
}

function clearEmployeeCachedStorage() {
  if (typeof window === 'undefined' || !window.localStorage) return;

  if (flushTimer) {
    clearTimeout(flushTimer);
    flushTimer = null;
  }
  pendingUpserts.clear();
  pendingDeletes.clear();

  const keysToClear = [];
  for (let i = 0; i < window.localStorage.length; i += 1) {
    const k = window.localStorage.key(i);
    if (!k) continue;
    if (
      k.startsWith('hrms_emp_attendance_') ||
      k.startsWith('hrms_emp_regularisations') ||
      k.startsWith('hrms_emp_') ||
      k.startsWith('technomold_teamlead_') ||
      k.startsWith('nexora_') ||
      k.startsWith('hrms-admin-') ||
      k === 'hrms_employee_avatar_url' ||
      k === 'hrms_employee_profile_overrides' ||
      k === 'hrms_employee_settings' ||
      k === 'hrms_employee_sessions' ||
      k === 'hrms_profile' ||
      k === 'hrms_settings' ||
      k === 'hrms_sessions' ||
      k === 'superAdminProfile' ||
      k === 'superAdminFirstName'
    ) {
      keysToClear.push(k);
    }
  }

  const prevHydrating = isHydrating;
  isHydrating = true;
  try {
    for (const k of keysToClear) {
      window.localStorage.removeItem(k);
    }
  } finally {
    isHydrating = prevHydrating;
  }
}

export { clearEmployeeCachedStorage };

export function installPgStateSync() {
  if (installed || typeof window === 'undefined' || typeof Storage === 'undefined') {
    return;
  }
  installed = true;

  const origSetItem = Storage.prototype.setItem;
  const origGetItem = Storage.prototype.getItem;
  const origRemoveItem = Storage.prototype.removeItem;

  Storage.prototype.setItem = function patchedSetItem(key, value) {
    const strValue = String(value);
    const prevValue = this === window.localStorage ? origGetItem.call(this, key) : null;
    origSetItem.call(this, key, strValue);

    if (this === window.localStorage && !isHydrating && key !== 'hrms_live_sync_ping' && prevValue !== strValue) {
      if (isSyncableKey(key) && hasRealBackendSession()) {
        pendingDeletes.delete(key);
        pendingUpserts.set(key, strValue);
        scheduleFlush();
      }
      window.dispatchEvent(
        new CustomEvent('hrms:local-storage-mutated', {
          detail: { key, action: 'set' }
        })
      );
    }
  };

  Storage.prototype.removeItem = function patchedRemoveItem(key) {
    const hadKey = this === window.localStorage ? origGetItem.call(this, key) !== null : false;
    origRemoveItem.call(this, key);

    if (this === window.localStorage && !isHydrating && key !== 'hrms_live_sync_ping') {
      if (isSyncableKey(key) && hasRealBackendSession()) {
        pendingUpserts.delete(key);
        pendingDeletes.add(key);
        scheduleFlush();
      }
      if (hadKey) {
        window.dispatchEvent(
          new CustomEvent('hrms:local-storage-mutated', {
            detail: { key, action: 'remove' }
          })
        );
      }
    }
  };

  window.addEventListener('pagehide', () => {
    flushPendingStateWrites({ keepalive: true });
  });
}

installPgStateSync();
