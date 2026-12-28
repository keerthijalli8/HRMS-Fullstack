// src/services/settingsService.js
// Settings service managing employee UI preferences, notification alerts, security policies, and GPS privacy.

import { apiClient, hasBackendSession } from '../../../api/index.js';
import { INITIAL_EMPLOYEE } from '../data/employee.js';
import { authService } from './authService.js';
import { reportSaveError } from '../../../services/saveErrors.js';

const SETTINGS_STORAGE_KEY = 'hrms_employee_settings';

export const DEFAULT_SETTINGS = {
  // Preferences & Display
  density: 'normal', // 'normal' | 'compact'
  defaultLanding: '/', // '/', '/attendance', '/tasks', '/payroll'
  dateFormat: 'DD MMM YYYY', // 'DD MMM YYYY' | 'YYYY-MM-DD' | 'DD/MM/YYYY'
  timeFormat: '12h', // '12h' | '24h'
  currencyDisplay: 'lakhs', // 'lakhs' | 'standard'
  startOfWeek: 'monday', // 'monday' | 'sunday'
  timezone: 'Asia/Kolkata (IST UTC+5:30)',

  // Notifications
  emailPayslip: true,
  emailLeaveStatus: true,
  emailShiftUpdates: true,
  emailTaskReminders: true,
  emailAnnouncements: true,

  inAppPunchReminders: true,
  inAppBreakAlerts: true,
  soundEffects: false,
  desktopNotifications: false,

  // GPS & Privacy
  gpsHighAccuracy: true,
  geofenceAlerts: true,
  recordLocationTelemetry: true,

  // Security
  sessionTimeoutMins: 60
};

export const settingsService = {
  /**
   * Retrieves saved settings from localStorage, merging with defaults.
   */
  getSettings() {
    try {
      const stored = localStorage.getItem(SETTINGS_STORAGE_KEY);
      if (stored) {
        return { ...DEFAULT_SETTINGS, ...JSON.parse(stored) };
      }
    } catch (e) {
      console.warn('Failed to parse settings from localStorage', e);
    }
    return { ...DEFAULT_SETTINGS };
  },

  /**
   * Hydrates settings from PostgreSQL when authenticated, updating local cache.
   */
  async fetchSettingsFromServer() {
    if (!hasBackendSession()) {
      return this.getSettings();
    }
    try {
      const res = await apiClient.get('/v1/settings/me');
      const remote = res?.data && typeof res.data === 'object' ? res.data : {};
      const merged = { ...DEFAULT_SETTINGS, ...this.getSettings(), ...remote };
      localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(merged));
      if (merged.density) {
        this.applyDensity(merged.density);
      }
      return merged;
    } catch (e) {
      console.warn('Failed to load settings from server', e);
      return this.getSettings();
    }
  },

  /**
   * Saves updated settings to localStorage and syncs with PostgreSQL.
   */
  saveSettings(newSettings) {
    const current = this.getSettings();
    const updated = { ...current, ...newSettings };
    localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(updated));

    // Apply density attribute to document root
    if (updated.density) {
      this.applyDensity(updated.density);
    }

    if (hasBackendSession()) {
      apiClient.put('/v1/settings/me', { settings: updated }).catch(reportSaveError('Settings'));
    }

    return updated;
  },

  /**
   * Resets settings back to factory default.
   */
  resetSettings() {
    localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(DEFAULT_SETTINGS));
    this.applyDensity(DEFAULT_SETTINGS.density);
    if (hasBackendSession()) {
      apiClient.put('/v1/settings/me', { settings: DEFAULT_SETTINGS }).catch(reportSaveError('Settings'));
    }
    return { ...DEFAULT_SETTINGS };
  },

  /**
   * Applies density CSS variables via data-density attribute on :root
   */
  applyDensity(density) {
    if (typeof document !== 'undefined') {
      if (density === 'compact') {
        document.documentElement.setAttribute('data-density', 'compact');
      } else {
        document.documentElement.removeAttribute('data-density');
      }
    }
  },

  /**
   * Exports employee data package (GDPR / Indian DPDP Act compliance).
   */
  exportDataPackage(user = null) {
    const settings = this.getSettings();
    const profile = authService.getStoredProfile(user);
    const dataPackage = {
      exportedAt: new Date().toISOString(),
      complianceNote: 'Self-Service Personal Data Export · India DPDP Act 2023 Compliant',
      employee: {
        id: profile.id,
        name: profile.name,
        email: profile.workEmail,
        designation: profile.designation,
        department: profile.department,
        reportingTo: profile.reportingManager,
        joinedDate: profile.joiningDate || user?.joiningDate,
        shift: profile.shift
      },
      preferences: settings
    };

    const blob = new Blob([JSON.stringify(dataPackage, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `hrms_data_export_${INITIAL_EMPLOYEE.id}_${Date.now()}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);

    return true;
  }
};

