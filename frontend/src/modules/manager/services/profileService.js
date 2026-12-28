// Mock Profile and Settings Service
// Mock only. Replace with real API in production.

import { apiClient, hasBackendSession } from '../../../api/index.js';
import { defaultProfile } from '../data/profile';
import { defaultSettings } from '../data/settings';
import { initialSessions } from '../data/sessions';

const STORAGE_KEYS = {
  PROFILE: 'hrms_profile',
  SETTINGS: 'hrms_settings',
  SESSIONS: 'hrms_sessions',
};

// Simulate realistic network delay (400–700ms)
function delay(min = 400, max = 700) {
  const ms = Math.floor(Math.random() * (max - min + 1)) + min;
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export const profileService = {
  // 1. Get Profile
  async getProfile() {
    if (hasBackendSession()) {
      try {
        const res = await apiClient.get('/v1/auth/me');
        const me = res?.user || res?.data;
        if (me && typeof me === 'object') {
          const mapped = {
            ...(me.profile || {}),
            id: me.employeeId || me.id,
            employeeId: me.employeeId || me.id,
            name: me.name || '',
            workEmail: me.email || '',
            department: me.department || '',
            designation: me.designation || '',
            role: me.role || 'MANAGER',
            phone: me.phone || '',
            mobile: me.phone || '',
          };
          return mapped;
        }
      } catch {}
      return {};
    }
    await delay();
    try {
      const stored = localStorage.getItem(STORAGE_KEYS.PROFILE);
      if (stored) {
        const parsed = JSON.parse(stored);
        if (parsed.name === 'Priya Nair') {
          parsed.name = 'Lokesh Kumar';
          parsed.preferredName = 'Lokesh';
          parsed.avatar = 'LK';
          parsed.workEmail = 'lokesh.kumar@company.in';
          localStorage.setItem(STORAGE_KEYS.PROFILE, JSON.stringify(parsed));
        }
        return parsed;
      }
    } catch (e) {
      console.warn('Failed to parse hrms_profile from localStorage:', e);
    }
    // Initialize with default
    localStorage.setItem(STORAGE_KEYS.PROFILE, JSON.stringify(defaultProfile));
    return defaultProfile;
  },

  // 2. Update Profile. The server must accept the change before the page shows it.
  async updateProfile(updates) {
    if (hasBackendSession()) {
      await apiClient.put('/v1/auth/profile', {
        ...(updates.name && { name: updates.name }),
        ...((updates.phone || updates.mobile) && { phone: updates.phone || updates.mobile }),
        profile: updates,
      });
      return this.getProfile();
    }
    await delay(500, 700);
    const updated = { ...(await this.getProfile()), ...updates };
    localStorage.setItem(STORAGE_KEYS.PROFILE, JSON.stringify(updated));
    return updated;
  },

  // 3. Upload Photo (validated max 2MB, JPG/PNG)
  async uploadPhoto(dataUrl) {
    return this.updateProfile({ avatarUrl: dataUrl, photoUrl: dataUrl });
  },

  // 4. Remove Photo
  async removePhoto() {
    return this.updateProfile({ avatarUrl: '', photoUrl: '' });
  },

  // 5. Get Settings
  async getSettings() {
    if (hasBackendSession()) {
      try {
        const res = await apiClient.get('/v1/settings/me');
        if (res?.data && typeof res.data === 'object' && Object.keys(res.data).length) {
          const merged = { ...defaultSettings, ...res.data };
          localStorage.setItem(STORAGE_KEYS.SETTINGS, JSON.stringify(merged));
          return merged;
        }
      } catch {}
      return defaultSettings;
    }
    await delay();
    try {
      const stored = localStorage.getItem(STORAGE_KEYS.SETTINGS);
      if (stored) {
        return JSON.parse(stored);
      }
    } catch (e) {
      console.warn('Failed to parse hrms_settings from localStorage:', e);
    }
    localStorage.setItem(STORAGE_KEYS.SETTINGS, JSON.stringify(defaultSettings));
    return defaultSettings;
  },

  // 6. Update Settings
  async updateSettings(sectionKey, sectionValues) {
    await delay(500, 700);
    const current = await this.getSettings();
    const updated = {
      ...current,
      [sectionKey]: {
        ...current[sectionKey],
        ...sectionValues,
      },
    };

    if (hasBackendSession()) await apiClient.put('/v1/settings/me', { settings: updated });
    localStorage.setItem(STORAGE_KEYS.SETTINGS, JSON.stringify(updated));
    return updated;
  },


};
