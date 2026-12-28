// src/services/liveSync.js
// Unified cross-dashboard, cross-tab, and cross-session real-time synchronization engine.
import { API_BASE, getStoredToken } from '../api/client.js';
import { hydrateDashboardStateFromServer } from './pgStateSync.js';

const CHANNEL_NAME = 'hrms_live_sync_v1';
const STORAGE_PING_KEY = 'hrms_live_sync_ping';

let initialized = false;
let channel = null;
let eventSource = null;
let sseStatus = 'idle'; // 'idle' | 'connecting' | 'open' | 'unsupported' | 'error'
let revisionUnsupported = false;
let lastKnownRevision = 0;
let knownServer = '';
let lastStateHydrateAt = 0;
let lastFocusSyncAt = 0;
let revisionTimer = null;
let sseReconnectTimer = null;
let syncPausedUntil = 0;

function hasRealBackendSession() {
  const token = getStoredToken();
  return Boolean(token && !token.startsWith('hrms-test-only:'));
}

// Which topics a changed API path affects. backend/app/core/live_sync.py holds the same list.
const PATH_TOPICS = [
  [['/leave'], 'leaves notifications attendance payroll'],
  [['/attendance'], 'attendance notifications shifts'],
  [['/shift'], 'shifts attendance notifications'],
  [['/employee', '/hrms/', '/access', '/suspensions', '/approval-requests', '/users'], 'employees users departments leaves attendance tasks notifications'],
  [['/department'], 'departments employees leaves attendance tasks'],
  [['/task'], 'tasks notifications'],
  [['/announcement'], 'announcements notifications'],
  [['/holiday'], 'holidays attendance notifications'],
  [['/notification'], 'notifications'],
  [['/it/', '/asset', '/software'], 'it_assets audit notifications'],
  [['/support', '/ticket'], 'tickets audit notifications'],
  [['/audit'], 'audit'],
  [['/payroll'], 'payroll billing notifications'],
  [['/billing', '/plan', '/subscription', '/license'], 'billing tenants organization platform notifications'],
  [['/performance'], 'performance notifications'],
  [['/recruitment', '/careers'], 'recruitment employees documents'],
  [['/document', '/onboarding', '/offboarding'], 'documents employees recruitment notifications'],
  [['/organization', '/platform', '/tenant'], 'tenants organization platform billing users settings'],
  [['/branch'], 'branches tenants organization'],
  [['/permission'], 'permissions settings admin'],
  [['/setting', '/admin'], 'settings admin organization'],
  [['/state'], 'state'],
  [['/meeting'], 'meetings notifications'],
  [['/project'], 'projects tasks notifications'],
  [['/timesheet'], 'timesheets notifications'],
];

/** Topics to refresh after a change at `path`. Only an unknown path refreshes everything. */
export function inferTopicsFromPath(path) {
  const p = String(path || '').toLowerCase();
  const topics = new Set();
  PATH_TOPICS.forEach(([fragments, names]) => {
    if (fragments.some((fragment) => p.includes(fragment))) names.split(' ').forEach((name) => topics.add(name));
  });
  return topics.size ? Array.from(topics) : ['all'];
}

export function inferTopicsFromStorageKey(key) {
  const k = String(key || '').toLowerCase();
  const topics = new Set(['state']);
  if (!k) {
    topics.add('all');
    return Array.from(topics);
  }
  if (k.includes('leave') || k.includes('approval')) {
    topics.add('leaves');
    topics.add('notifications');
    topics.add('attendance');
  }
  if (k.includes('attendance') || k.includes('punch') || k.includes('reg_') || k.includes('wfo')) {
    topics.add('attendance');
    topics.add('shifts');
  }
  if (k.includes('emp') || k.includes('team') || k.includes('member') || k.includes('staff')) {
    topics.add('employees');
    topics.add('users');
  }
  if (k.includes('dept') || k.includes('department')) {
    topics.add('departments');
    topics.add('employees');
  }
  if (k.includes('task')) topics.add('tasks');
  if (k.includes('ann')) {
    topics.add('announcements');
    topics.add('notifications');
  }
  if (k.includes('holiday')) topics.add('holidays');
  if (k.includes('notif')) topics.add('notifications');
  if (k.includes('it_admin') || k.includes('asset') || k.includes('software') || k.includes('ticket')) {
    topics.add('it_assets');
    topics.add('tickets');
    topics.add('audit');
  }
  if (k.includes('audit')) topics.add('audit');
  if (k.includes('payroll') || k.includes('lop') || k.includes('benefit')) {
    topics.add('payroll');
  }
  if (k.includes('perf')) topics.add('performance');
  if (k.includes('shift')) topics.add('shifts');
  if (
    k.includes('tenant') ||
    k.includes('subscription') ||
    k.includes('plan') ||
    k.includes('platform') ||
    k.includes('billing') ||
    k.includes('org') ||
    k.includes('activation')
  ) {
    topics.add('tenants');
    topics.add('organization');
    topics.add('platform');
    topics.add('billing');
    topics.add('users');
  }
  if (k.includes('setting') || k.includes('branding') || k.includes('workflow')) {
    topics.add('settings');
    topics.add('admin');
  }
  if (k.includes('branch')) {
    topics.add('branches');
    topics.add('tenants');
    topics.add('organization');
  }
  return Array.from(topics);
}

function normalizeTopics(input) {
  if (!input) return ['all'];
  const list = Array.isArray(input) ? input : [input];
  const out = list
    .map((t) => String(t || '').trim().toLowerCase())
    .filter(Boolean);
  return out.length ? out : ['all'];
}

function emitSameTab(topics, detail = {}) {
  if (typeof window === 'undefined') return;
  const normalized = normalizeTopics(topics);
  window.dispatchEvent(
    new CustomEvent('hrms:sync', {
      detail: {
        topics: normalized,
        ts: Date.now(),
        ...detail,
      },
    })
  );
}

export function publishLiveSync(topics = ['all'], detail = {}) {
  const normalized = normalizeTopics(topics);
  emitSameTab(normalized, { ...detail, source: detail.source || 'local' });

  if (detail.remoteOnly) return;

  if (channel) {
    try {
      channel.postMessage({
        topics: normalized,
        ts: Date.now(),
        revision: detail.revision || lastKnownRevision,
        reason: detail.reason || 'mutation',
      });
    } catch {
      // Ignore closed BroadcastChannel
    }
  }

  if (typeof window !== 'undefined' && window.localStorage) {
    try {
      window.localStorage.setItem(
        STORAGE_PING_KEY,
        JSON.stringify({
          topics: normalized,
          ts: Date.now(),
          nonce: Math.random().toString(36).slice(2, 8),
        })
      );
    } catch {
      // Ignore quota / privacy mode
    }
  }
}

async function triggerStateHydrationIfNeeded(force = false) {
  if (!hasRealBackendSession() || Date.now() < syncPausedUntil) return;
  const now = Date.now();
  if (!force && now - lastStateHydrateAt < 1000) return;
  lastStateHydrateAt = now;
  await hydrateDashboardStateFromServer().catch(() => false);
}

function handleServerSyncPayload(payload) {
  if (!payload || typeof payload !== 'object') return;
  const rev = Number(payload.revision || 0);
  if (!rev) return;

  // After a server restart revisions start again from 1, and changes made meanwhile are unknown.
  const restarted = Boolean(knownServer && payload.server && payload.server !== knownServer);
  knownServer = payload.server || knownServer;
  if (!restarted && rev <= lastKnownRevision) return;

  const previous = lastKnownRevision;
  lastKnownRevision = rev;
  if (!restarted && previous === 0) return;

  // Compare every topic, so nothing is lost when a notice was missed while reconnecting.
  const changed = Object.entries(payload.topics || {})
    .filter(([, topicRevision]) => Number(topicRevision) > previous)
    .map(([topic]) => topic);
  const changedTopics = restarted || !changed.length ? ['all'] : changed;

  if (changedTopics.includes('state') || changedTopics.includes('all')) {
    triggerStateHydrationIfNeeded(true);
  }

  emitSameTab(changedTopics, { revision: rev, reason: 'server-push', remote: true });
}

function connectSse() {
  if (typeof window === 'undefined' || typeof EventSource === 'undefined') {
    sseStatus = 'unsupported';
    return;
  }
  if (!hasRealBackendSession() || revisionUnsupported || sseStatus === 'unsupported') return;
  if (eventSource && (eventSource.readyState === EventSource.OPEN || eventSource.readyState === EventSource.CONNECTING)) {
    return;
  }

  sseStatus = 'connecting';
  try {
    const es = new EventSource(`${API_BASE}/v1/sync/events`);
    eventSource = es;

    es.onopen = () => {
      sseStatus = 'open';
    };

    es.addEventListener('sync', (evt) => {
      sseStatus = 'open';
      try {
        const parsed = JSON.parse(evt.data);
        handleServerSyncPayload(parsed);
      } catch {
        // Ignore malformed frame
      }
    });

    es.onerror = () => {
      es.close();
      if (eventSource === es) eventSource = null;
      sseStatus = 'error';
      if (sseReconnectTimer) window.clearTimeout(sseReconnectTimer);
      if (!revisionUnsupported) {
        sseReconnectTimer = window.setTimeout(() => {
          if (hasRealBackendSession() && !revisionUnsupported) {
            pollServerRevision(true);
          }
        }, 5000);
      }
    };
  } catch {
    sseStatus = 'unsupported';
  }
}

async function pollServerRevision(force = false) {
  if (typeof window === 'undefined' || !hasRealBackendSession() || revisionUnsupported) return;
  if (Date.now() < syncPausedUntil) return;
  if (!force && document.visibilityState !== 'visible') return;
  if (!force && sseStatus === 'open') return;

  try {
    const res = await fetch(`${API_BASE}/v1/sync/revision`, { method: 'GET' });
    if (res.status === 404) {
      revisionUnsupported = true;
      sseStatus = 'unsupported';
      if (sseReconnectTimer) {
        window.clearTimeout(sseReconnectTimer);
        sseReconnectTimer = null;
      }
      if (eventSource) {
        eventSource.close();
        eventSource = null;
      }
      return;
    }
    if (!res.ok) return;
    const data = await res.json().catch(() => null);
    if (data) {
      handleServerSyncPayload(data);
      if (sseStatus !== 'open' && sseStatus !== 'unsupported') {
        connectSse();
      }
    }
  } catch {
    // Backend temporarily unreachable; keep silent
  }
}

export function isBackendLiveSyncActive() {
  return hasRealBackendSession() && !revisionUnsupported && (sseStatus === 'open' || lastKnownRevision > 0);
}

export function startLiveSync() {
  if (initialized || typeof window === 'undefined') return;
  initialized = true;

  if (typeof BroadcastChannel !== 'undefined') {
    try {
      channel = new BroadcastChannel(CHANNEL_NAME);
      channel.onmessage = (evt) => {
        const topics = evt?.data?.topics;
        if (Array.isArray(topics) && topics.length) {
          emitSameTab(topics, {
            revision: evt.data.revision,
            reason: 'broadcast-channel',
            remote: true,
          });
        }
      };
    } catch {
      channel = null;
    }
  }

  window.addEventListener('hrms:api-mutated', (evt) => {
    const path = evt?.detail?.path || '';
    const topics = inferTopicsFromPath(path);
    publishLiveSync(topics, { reason: 'api-mutation', path });
    if (path.startsWith('/api/state') || path.startsWith('/state')) {
      publishLiveSync(['state'], { reason: 'api-mutation', path });
    }
  });

  window.addEventListener('hrms:local-storage-mutated', (evt) => {
    const key = evt?.detail?.key;
    if (!key) return;
    const topics = inferTopicsFromStorageKey(key);
    emitSameTab(topics, { reason: 'local-storage', key });
  });

  window.addEventListener('hrms:state-hydrated', (evt) => {
    const changedKeys = Array.isArray(evt?.detail?.changedKeys) ? evt.detail.changedKeys : [];
    const topicSet = new Set(['state']);
    if (changedKeys.length === 0) {
      topicSet.add('all');
    } else {
      changedKeys.forEach((k) => {
        inferTopicsFromStorageKey(k).forEach((t) => topicSet.add(t));
      });
    }
    emitSameTab(Array.from(topicSet), {
      reason: 'state-hydrated',
      changedKeys,
      remote: true,
    });
  });

  window.addEventListener('hrms:auth-changed', (evt) => {
    syncPausedUntil = 0;
    if (evt?.detail?.employeeId && hasRealBackendSession()) {
      revisionUnsupported = false;
      sseStatus = 'idle';
      pollServerRevision(true);
    } else if (eventSource) {
      eventSource.close();
      eventSource = null;
      sseStatus = 'idle';
    }
  });

  window.addEventListener('hrms:auth-error', () => {
    syncPausedUntil = Date.now() + 60000;
    if (eventSource) {
      eventSource.close();
      eventSource = null;
      sseStatus = 'idle';
    }
  });

  // BUG-001: Close EventSource on pagehide so BFCache never exhausts Chrome's 6-connection/origin limit
  window.addEventListener('pagehide', () => {
    if (eventSource) {
      eventSource.close();
      eventSource = null;
      sseStatus = 'idle';
    }
  });
  window.addEventListener('pageshow', (evt) => {
    if (evt.persisted && hasRealBackendSession() && !eventSource) {
      try {
        pollServerRevision(true);
      } catch {
        // Ignore reconnect error
      }
    }
  });

  window.addEventListener('storage', (evt) => {
    if (evt.key === 'hrms_face_jwt') {
      if (hasRealBackendSession()) {
        pollServerRevision(true);
      }
      return;
    }
    if (evt.key === STORAGE_PING_KEY && evt.newValue) {
      try {
        const parsed = JSON.parse(evt.newValue);
        if (Array.isArray(parsed?.topics)) {
          emitSameTab(parsed.topics, { reason: 'storage-ping', remote: true });
        }
      } catch {
        // Ignore parse error
      }
      return;
    }
    if (evt.key) {
      emitSameTab(inferTopicsFromStorageKey(evt.key), {
        reason: 'storage',
        key: evt.key,
        remote: true,
      });
    } else {
      emitSameTab(['all'], { reason: 'storage-clear', remote: true });
    }
  });

  const handleResume = () => {
    if (Date.now() < syncPausedUntil) return;
    const now = Date.now();
    if (now - lastFocusSyncAt < 1500) return;
    lastFocusSyncAt = now;
    if (hasRealBackendSession()) {
      pollServerRevision(true);
      triggerStateHydrationIfNeeded(false);
    }
  };

  window.addEventListener('focus', handleResume);
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') handleResume();
  });

  if (hasRealBackendSession()) {
    pollServerRevision(true);
  }

  revisionTimer = window.setInterval(() => {
    if (!hasRealBackendSession()) return;
    if (sseStatus !== 'open' && !revisionUnsupported) {
      pollServerRevision(false);
    }
  }, 5000);
}

/**
 * Subscribe any dashboard or page to automatic live synchronization.
 * Fires cleanly on SSE push, cross-tab storage/BroadcastChannel updates,
 * same-tab API mutations, state hydration, window focus, and fallback polling
 * (only when live backend SSE/revision tracking is unavailable).
 */
export function subscribeLiveSync(
  topics,
  callback,
  { pollIntervalMs = 8000, debounceMs = 150, triggerOnFocus = true } = {}
) {
  startLiveSync();
  if (typeof window === 'undefined' || typeof callback !== 'function') {
    return () => {};
  }

  const wanted = new Set(normalizeTopics(topics));
  const wantsAll = wanted.has('all') || wanted.has('*');
  let debounceTimer = null;
  let lastTriggerAt = 0;
  let waitingSince = 0;

  const matches = (incomingTopics) => {
    if (wantsAll) return true;
    const list = normalizeTopics(incomingTopics);
    if (list.includes('*') || list.includes('all')) return true;
    return list.some((t) => wanted.has(t));
  };

  const scheduleInvoke = (reason, payloadTopics) => {
    if (Date.now() < syncPausedUntil) return;
    if (debounceTimer) window.clearTimeout(debounceTimer);
    else waitingSince = Date.now();
    // Changes that keep coming are grouped, but a page never waits more than a second.
    const delay = Math.min(debounceMs, Math.max(0, waitingSince + 1000 - Date.now()));
    debounceTimer = window.setTimeout(() => {
      debounceTimer = null;
      if (Date.now() < syncPausedUntil) return;
      lastTriggerAt = Date.now();
      Promise.resolve(callback({ reason, topics: payloadTopics })).catch(() => {});
    }, delay);
  };

  const handleSyncEvent = (evt) => {
    const incomingTopics = evt?.detail?.topics || ['all'];
    if (!matches(incomingTopics)) return;
    scheduleInvoke(evt?.detail?.reason || 'sync', incomingTopics);
  };

  const handleFocusOrVisible = () => {
    if (!triggerOnFocus) return;
    if (document.visibilityState !== 'visible') return;
    if (Date.now() - lastTriggerAt < 1800) return;
    scheduleInvoke('focus', Array.from(wanted));
  };

  let fallbackIntervalId = null;
  if (pollIntervalMs > 0) {
    fallbackIntervalId = window.setInterval(() => {
      if (Date.now() < syncPausedUntil) return;
      if (document.visibilityState !== 'visible') return;
      // Skip blind periodic fetches when FastAPI SSE/revision monitoring is actively connected,
      // because backend push/revision polling notifies us only on real changes.
      if (isBackendLiveSyncActive() && sseStatus === 'open') return;
      if (hasRealBackendSession() && !revisionUnsupported && sseStatus !== 'unsupported') {
        // pollServerRevision handles detecting remote backend changes cheaply
        return;
      }
      if (Date.now() - lastTriggerAt < pollIntervalMs - 500) return;
      scheduleInvoke('poll', Array.from(wanted));
    }, pollIntervalMs);
  }

  window.addEventListener('hrms:sync', handleSyncEvent);
  if (triggerOnFocus) {
    window.addEventListener('focus', handleFocusOrVisible);
    document.addEventListener('visibilitychange', handleFocusOrVisible);
  }

  return () => {
    if (debounceTimer) window.clearTimeout(debounceTimer);
    if (fallbackIntervalId) window.clearInterval(fallbackIntervalId);
    window.removeEventListener('hrms:sync', handleSyncEvent);
    if (triggerOnFocus) {
      window.removeEventListener('focus', handleFocusOrVisible);
      document.removeEventListener('visibilitychange', handleFocusOrVisible);
    }
  };
}

startLiveSync();
