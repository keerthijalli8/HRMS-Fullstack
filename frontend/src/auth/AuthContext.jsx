// src/auth/AuthContext.jsx
import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import { API_BASE, apiClient, authApi, getStoredRefreshToken, getStoredToken, hasBackendSession, setStoredToken, setStoredRefreshToken } from '../api/index.js';
import { pinStoredTokenToTab, getTokenExpirationMs } from '../api/client.js';
import {
  hydrateDashboardStateFromServer,
  flushPendingStateWrites,
  clearEmployeeCachedStorage
} from '../services/pgStateSync.js';
import { subscribeLiveSync } from '../services/liveSync.js';
import { normalizeRoles, getHighestPriorityRole } from './roles.js';
import {
  makeDefaultPermissions,
  normalizePermissionState,
  resolveLocalPermissions,
  hasModuleAccess,
  hasActionAccess,
} from './permissions.js';

export const AuthContext = createContext(null);

const PENDING_2FA_KEY = 'hrms_pending_2fa';
// Face recognition is switched off until VITE_FACE_ENABLED=true is set at build time.
// While it is off (and always in local development) sign-in is email + password only and
// nobody is sent to face enrollment.
export const FACE_ENABLED = String(import.meta.env.VITE_FACE_ENABLED || "false").toLowerCase() === "true";
const LOCAL_PASSWORD_ONLY_MODE = import.meta.env.DEV || !FACE_ENABLED;

function getInitialPending2FA() {
  if (LOCAL_PASSWORD_ONLY_MODE) {
    try {
      sessionStorage.removeItem(PENDING_2FA_KEY);
    } catch {
      // ignore storage failures
    }
    return null;
  }
  try {
    if (typeof window !== 'undefined' && window.location.hash.includes('p2fa=')) {
      const hashParams = new URLSearchParams(window.location.hash.replace(/^#/, ''));
      const raw = hashParams.get('p2fa');
      if (raw) {
        const parsed = JSON.parse(decodeURIComponent(raw));
        window.history.replaceState(null, '', window.location.pathname + window.location.search);
        if (parsed && (!parsed.challengeExpiresAt || Date.now() < parsed.challengeExpiresAt)) {
          sessionStorage.setItem(PENDING_2FA_KEY, JSON.stringify(parsed));
          return parsed;
        }
      }
    }
    if (typeof sessionStorage !== 'undefined') {
      const stored = sessionStorage.getItem(PENDING_2FA_KEY);
      if (stored) {
        const parsed = JSON.parse(stored);
        if (parsed && (!parsed.challengeExpiresAt || Date.now() < parsed.challengeExpiresAt)) {
          return parsed;
        }
        sessionStorage.removeItem(PENDING_2FA_KEY);
      }
    }
  } catch (err) {
    console.warn('Failed to parse pending 2FA state:', err);
  }
  return null;
}

export function normalizeUser(rawUser) {
  if (!rawUser) return null;
  const employeeId = rawUser.employee_id || rawUser.employeeId || rawUser.id;
  const faceEnrolled = LOCAL_PASSWORD_ONLY_MODE || Boolean(
    rawUser.face_enrolled !== undefined ? rawUser.face_enrolled : rawUser.faceEnrolled
  );
  const faceLoginPolicy = LOCAL_PASSWORD_ONLY_MODE
    ? 'OFF'
    : rawUser.face_login_policy || rawUser.faceLoginPolicy || 'OPTIONAL';
  const roles = normalizeRoles(rawUser);
  const primaryRole = getHighestPriorityRole(roles);
  const resolvedName =
    (typeof rawUser.name === 'string' && rawUser.name.trim()) ||
    (typeof rawUser.fullName === 'string' && rawUser.fullName.trim()) ||
    (typeof rawUser.displayName === 'string' && rawUser.displayName.trim()) ||
    (typeof rawUser.email === 'string' && rawUser.email.trim()) ||
    '';

  return {
    ...rawUser,
    id: rawUser.id || employeeId,
    name: resolvedName,
    avatarUrl: rawUser.avatarUrl || rawUser.profile?.avatarUrl || rawUser.profile?.photoUrl || null,
    roles,
    role: rawUser.role || primaryRole,
    primaryRole,
    employee_id: employeeId,
    employeeId,
    face_enrolled: faceEnrolled,
    faceEnrolled,
    face_login_policy: faceLoginPolicy,
    faceLoginPolicy,
    enrollment_status:
      rawUser.enrollment_status ||
      rawUser.enrollmentStatus ||
      (faceEnrolled ? 'APPROVED' : 'NOT_ENROLLED')
  };
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [token, setToken] = useState(() => getStoredToken());
  const [loading, setLoading] = useState(true);
  const [pending2FA, setPending2FAState] = useState(getInitialPending2FA);
  const [permissions, setPermissions] = useState(() => makeDefaultPermissions('Employee'));

  const refreshPermissions = useCallback(async (targetUser = null) => {
    const activeUser = targetUser || user;
    if (!activeUser) {
      setPermissions(makeDefaultPermissions('Employee'));
      return null;
    }
    const activeToken = getStoredToken();
    if (activeToken && !activeToken.startsWith('hrms-test-only:')) {
      try {
        const res = await apiClient.get('/v1/permissions/me');
        if (res?.data && typeof res.data === 'object') {
          const normalized = normalizePermissionState(res.data, activeUser.role);
          setPermissions(normalized);
          return normalized;
        }
      } catch {
        // Fallback to locally stored role/user permissions
      }
    }
    const localPerms = resolveLocalPermissions(activeUser);
    setPermissions(localPerms);
    return localPerms;
  }, [user]);

  const setPending2FA = useCallback((valOrUpdater) => {
    setPending2FAState((prev) => {
      const next = typeof valOrUpdater === 'function' ? valOrUpdater(prev) : valOrUpdater;
      try {
        if (next) {
          sessionStorage.setItem(PENDING_2FA_KEY, JSON.stringify(next));
        } else {
          sessionStorage.removeItem(PENDING_2FA_KEY);
        }
      } catch {
        // ignore storage failures
      }
      return next;
    });
  }, []);

  useEffect(() => {
    let active = true;
    const safetyTimer = setTimeout(() => {
      if (active) setLoading(false);
    }, 5000);

    async function loadUser() {
      if (!token) {
        if (active) {
          setUser(null);
          setLoading(false);
        }
        return;
      }
      if (user) {
        if (active) setLoading(false);
        return;
      }
      try {
        const res = await authApi.getMe();
        pinStoredTokenToTab(token);
        if (active) setUser(normalizeUser(res.user));
        hydrateDashboardStateFromServer().catch(() => false);
      } catch (err) {
        console.warn('Session expired or invalid:', err);
        setStoredToken(null);
        if (active) {
          setToken(null);
          setUser(null);
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    loadUser();

    return () => {
      active = false;
      clearTimeout(safetyTimer);
    };
  }, [token, user]);

  useEffect(() => {
    const handleAuthError = () => {
      setStoredToken(null);
      setStoredRefreshToken(null);
      setToken(null);
      setUser(null);
      if (typeof window !== 'undefined') {
        window.dispatchEvent(
          new CustomEvent('hrms:auth-changed', { detail: { employeeId: null } })
        );
      }
    };
    window.addEventListener('hrms:auth-error', handleAuthError);
    return () => window.removeEventListener('hrms:auth-error', handleAuthError);
  }, []);

  useEffect(() => {
    if (!token || token.startsWith('hrms-test-only:')) return undefined;

    const verifyTokenNotExpired = () => {
      if (!getStoredToken()) {
        window.dispatchEvent(
          new CustomEvent('hrms:auth-error', {
            detail: { status: 401, code: 'TOKEN_EXPIRED', message: 'Your session has expired. Please sign in again.' }
          })
        );
      }
    };

    const expMs = getTokenExpirationMs(token);
    let expiryTimer = null;
    if (expMs !== null) {
      const remainingMs = Math.max(0, expMs - Date.now());
      if (remainingMs <= 2147483647) {
        expiryTimer = window.setTimeout(verifyTokenNotExpired, remainingMs + 50);
      }
    }

    const handleVisibilityOrFocus = () => {
      if (document.visibilityState === 'visible') {
        verifyTokenNotExpired();
      }
    };

    window.addEventListener('focus', verifyTokenNotExpired);
    document.addEventListener('visibilitychange', handleVisibilityOrFocus);
    return () => {
      if (expiryTimer !== null) window.clearTimeout(expiryTimer);
      window.removeEventListener('focus', verifyTokenNotExpired);
      document.removeEventListener('visibilitychange', handleVisibilityOrFocus);
    };
  }, [token]);

  const applyAuthenticatedSession = async (res) => {
    clearEmployeeCachedStorage();
    const accessToken = res.token || res.accessToken;
    if (accessToken) {
      setStoredToken(accessToken);
    }
    if (res.refreshToken) {
      setStoredRefreshToken(res.refreshToken);
    }
    let rawUser = res.user;
    if (accessToken && !accessToken.startsWith('hrms-test-only:') && (!rawUser?.name || !rawUser?.department)) {
      try {
        const meRes = await authApi.getMe();
        if (meRes?.user) {
          rawUser = { ...rawUser, ...meRes.user };
        }
      } catch {
        // Keep login payload if /me fails
      }
    }
    const normalized = normalizeUser(rawUser);
    // Commit token, user, and pending2FA together in one React 18 batch so
    // auth guards and /login redirects never observe an intermediate token-only state.
    if (accessToken) {
      setToken(accessToken);
    }
    setUser(normalized);
    setPending2FA(null);
    setLoading(false);
    if (typeof window !== 'undefined') {
      window.dispatchEvent(
        new CustomEvent('hrms:auth-changed', {
          detail: { employeeId: normalized?.employeeId || null }
        })
      );
    }
    // Hydrate dashboard state asynchronously so slow /api/state never blocks login navigation
    hydrateDashboardStateFromServer().catch(() => false);
    return normalized;
  };

  const login = async (identifier, password) => {
    // A stale challenge is not allowed to survive a new password-login attempt.
    setPending2FA(null);
    const res = await authApi.login(identifier, password);

    if (res.status === 'FACE_VERIFICATION_REQUIRED') {
      setPending2FA({
        tempToken: res.tempToken,
        challengeToken: res.challengeToken,
        challengeType: res.challengeType,
        challengeExpiresAt: res.challengeExpiresAt,
        challengeTtlSeconds: res.challengeTtlSeconds,
        employee: res.employee
      });
      return {
        requiresFace: true,
        employee: res.employee,
        challengeType: res.challengeType
      };
    }

    if (res.status === 'AUTHENTICATED' || ((res.token || res.accessToken) && res.user)) {
      const normalized = await applyAuthenticatedSession(res);
      return {
        requiresFace: false,
        needsFaceEnrollment: Boolean(res.needsFaceEnrollment),
        user: normalized
      };
    }

    throw new Error('Unexpected authentication response status');
  };

  const refreshChallenge = async () => {
    if (!pending2FA?.tempToken) {
      throw new Error('No active 2FA session.');
    }
    const res = await authApi.requestChallenge(pending2FA.tempToken);
    setPending2FA(prev => (prev ? {
      ...prev,
      challengeToken: res.challengeToken,
      challengeType: res.challengeType,
      challengeExpiresAt: res.expiresAt,
      challengeTtlSeconds: res.ttlSeconds
    } : null));
    return res;
  };

  const completeFaceLogin = async (frames, skip = false) => {
    if (!pending2FA?.tempToken) {
      throw new Error('No pending face verification session found.');
    }
    const res = await authApi.faceVerify({
      tempToken: pending2FA.tempToken,
      challengeToken: pending2FA.challengeToken,
      frames,
      skipFace: skip
    });
    if (res.status === 'AUTHENTICATED' || ((res.token || res.accessToken) && res.user)) {
      const normalized = await applyAuthenticatedSession(res);
      return { ...res, user: normalized };
    }
    return res;
  };

  const requestFallbackOtp = async () => {
    if (!pending2FA?.tempToken) {
      throw new Error('No pending 2FA session found.');
    }
    return authApi.requestFallbackOtp({ tempToken: pending2FA.tempToken });
  };

  const completeOtpFallback = async ({ otpSessionId, otpCode }) => {
    const res = await authApi.verifyFallbackOtp({
      tempToken: pending2FA?.tempToken,
      otpSessionId,
      otpCode
    });
    if (res.status === 'AUTHENTICATED' || ((res.token || res.accessToken) && res.user)) {
      const normalized = await applyAuthenticatedSession(res);
      return { ...res, user: normalized };
    }
    return res;
  };

  const logout = () => {
    flushPendingStateWrites({ keepalive: true });
    if (hasBackendSession()) {
      // End the session on the server too, so a copied token stops working.
      fetch(`${API_BASE}/v1/auth/logout`, {
        method: 'POST',
        keepalive: true,
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getStoredToken()}` },
        body: JSON.stringify({ refreshToken: getStoredRefreshToken() || undefined }),
      }).catch(() => {});
    }
    clearEmployeeCachedStorage();
    setStoredToken(null);
    setStoredRefreshToken(null);
    setToken(null);
    setUser(null);
    setPending2FA(null);
    if (typeof window !== 'undefined') {
      window.dispatchEvent(
        new CustomEvent('hrms:auth-changed', { detail: { employeeId: null } })
      );
    }
  };

  const refreshUser = async () => {
    if (token) {
      const res = await authApi.getMe();
      const normalized = normalizeUser(res.user);
      setUser(normalized);
      return normalized;
    }
    return null;
  };

  /** Saves the person's own details. With a server session the server copy is the only copy. */
  const updateProfile = async (updates = {}) => {
    let changes = updates;
    if (hasBackendSession()) {
      const res = await apiClient.put('/v1/auth/profile', {
        name: updates.name || undefined,
        phone: updates.mobile || updates.phone || undefined,
        profile: updates
      });
      changes = { name: res.user.name, phone: res.user.phone, profile: res.user.profile };
      changes.avatarUrl = res.user.profile?.avatarUrl || null;
    } else {
      const scopeId = user?.employeeId || user?.employee_id || 'anonymous';
      const overrideKey = `hrms_employee_profile_overrides::${scopeId}`;
      try {
        const prev = JSON.parse(localStorage.getItem(overrideKey) || '{}');
        localStorage.setItem(overrideKey, JSON.stringify({ ...prev, ...updates }));
      } catch {
        // ignore storage errors
      }
    }
    const nextUser = user ? { ...user, ...changes } : null;
    setUser((prev) => (prev ? { ...prev, ...changes } : prev));
    return { user: nextUser };
  };

  const updateAvatar = async (avatarUrl) => {
    if (hasBackendSession()) {
      return updateProfile({ avatarUrl: avatarUrl || null });
    }
    const avatarKey = `hrms_employee_avatar_url::${user?.employeeId || user?.employee_id || 'anonymous'}`;
    try {
      if (avatarUrl) localStorage.setItem(avatarKey, avatarUrl);
      else localStorage.removeItem(avatarKey);
    } catch {
      // ignore storage errors
    }
    setUser((prev) => (prev ? { ...prev, avatarUrl: avatarUrl || null } : prev));
    return { user: user ? { ...user, avatarUrl: avatarUrl || null } : null };
  };

  const signedInId = user?.employeeId || null;
  useEffect(() => {
    if (!signedInId || !hasBackendSession()) return undefined;
    // When HR or Admin changes this person's record, show it here without a page reload.
    return subscribeLiveSync(['employees', 'users'], async () => {
      if (!hasBackendSession()) return;
      const res = await authApi.getMe();
      const fresh = normalizeUser(res.user);
      setUser((prev) => {
        if (!prev || prev.employeeId !== fresh.employeeId) return prev;
        const next = { ...prev, ...fresh };
        return JSON.stringify(next) === JSON.stringify(prev) ? prev : next;
      });
    }, { triggerOnFocus: false });
  }, [signedInId]);

  useEffect(() => {
    if (!user) {
      setPermissions(makeDefaultPermissions('Employee'));
      return undefined;
    }
    refreshPermissions(user);
    const unsubSync = subscribeLiveSync(['permissions', 'settings', 'admin'], () => {
      refreshPermissions(user);
    });
    const handleLocalUpdate = () => {
      refreshPermissions(user);
    };
    window.addEventListener('hrms:permissions-updated', handleLocalUpdate);
    return () => {
      unsubSync();
      window.removeEventListener('hrms:permissions-updated', handleLocalUpdate);
    };
  }, [user, refreshPermissions]);

  const canAccessModule = useCallback(
    (moduleName) => {
      if (user?.roles?.includes('SUPER_ADMIN')) return true;
      return hasModuleAccess(permissions, moduleName);
    },
    [permissions, user]
  );

  const canPerformAction = useCallback(
    (moduleName, actionName) => {
      if (user?.roles?.includes('SUPER_ADMIN')) return true;
      return hasActionAccess(permissions, moduleName, actionName);
    },
    [permissions, user]
  );

  const roles = user?.roles || [];
  const isHR = roles.some(r => ['ADMIN', 'HR', 'MANAGER'].includes(r));

  const needsFaceEnrollment = Boolean(
    user &&
    !user.face_enrolled &&
    user.enrollment_status !== 'PENDING_HR' &&
    user.face_login_policy !== 'OFF'
  );

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        loading,
        pending2FA,
        setPending2FA,
        login,
        refreshChallenge,
        completeFaceLogin,
        requestFallbackOtp,
        completeOtpFallback,
        logout,
        refreshUser,
        updateProfile,
        updateAvatar,
        isAuthenticated: !!user,
        isHR,
        needsFaceEnrollment,
        permissions,
        permissionScope: permissions?.scope || 'All Organization Workflows',
        canAccessModule,
        canPerformAction,
        refreshPermissions,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within AuthProvider');
  }
  return context;
}

export function usePermissions() {
  const { permissions, permissionScope, canAccessModule, canPerformAction, refreshPermissions } = useAuth();
  return { permissions, permissionScope, canAccessModule, canPerformAction, refreshPermissions };
}
