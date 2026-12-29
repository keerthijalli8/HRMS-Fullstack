import { Eye as PasswordEye, EyeOff as PasswordEyeOff } from 'lucide-react';
import React, { useState, useEffect, useMemo, useRef } from 'react';
import { useSearchParams } from 'react-router-dom';
import Card from '../components/Card';
import Switch from '../components/Switch';
import { apiClient } from '../../../api/index.js';
import Security from '../../../shared/Security.jsx';
import SettingsMenu, { SETTINGS_SECTIONS } from '../components/SettingsMenu';
import SessionsTable from '../components/SessionsTable';
import PreferenceMatrix from '../components/PreferenceMatrix';
import Drawer from '../components/Drawer';
import Tag from '../components/Tag';
import StatusPill from '../components/StatusPill';
import { ThemeToggleButton } from '../../../components/ThemeToggleButton';
import { AppearanceSettings } from '../../../components/AppearanceSettings';
import { useManagerProfile } from '../context/ManagerProfileContext';
import { profileService } from '../services/profileService';
import { defaultSettings } from '../data/settings';
import {
  Shield,
  Bell,
  Sliders,
  CheckCircle,
  Calendar,
  Eye,
  Key,
  Smartphone,
  Lock,
  Copy,
  Check,
  AlertTriangle,
  RotateCcw,
  Save,
  Download,
  Trash2,
  Plus,
  Send,
  CalendarDays,
  Clock,
  Info,
} from 'lucide-react';

export default function Settings({ onTriggerToast, onSendTestNotification }) {
  const { settings, updateSettingsSection } = useManagerProfile();
  const [searchParams, setSearchParams] = useSearchParams();

  // URL sync for active section (?section=security|notif|prefs|privacy)
  const [activeSection, setActiveSection] = useState(() => {
    const sec = searchParams.get('section');
    return ['security', 'notif', 'prefs', 'privacy'].includes(sec)
      ? sec
      : 'security';
  });

  useEffect(() => {
    const sec = searchParams.get('section');
    if (sec && ['security', 'notif', 'prefs', 'privacy'].includes(sec) && sec !== activeSection) {
      setActiveSection(sec);
    }
  }, [searchParams]);

  // Track pending section navigation for unsaved changes confirmation
  const [pendingSection, setPendingSection] = useState(null);
  const [isUnsavedDrawerOpen, setIsUnsavedDrawerOpen] = useState(false);

  // Synchronize URL on section change
  const navigateSection = (sectionId, bypassDirtyCheck = false) => {
    if (!bypassDirtyCheck && isCurrentSectionDirty(activeSection)) {
      setPendingSection(sectionId);
      setIsUnsavedDrawerOpen(true);
      return;
    }

    setActiveSection(sectionId);
    const next = new URLSearchParams(searchParams);
    next.set('section', sectionId);
    setSearchParams(next);
  };

  // ==========================================
  // Section 5.2: NOTIFICATIONS STATE
  // ==========================================
  const [notifState, setNotifState] = useState(() => ({
    preferenceMatrix: settings?.notifications?.preferenceMatrix || defaultSettings.notifications.preferenceMatrix,
    emailDigest: settings?.notifications?.emailDigest || defaultSettings.notifications.emailDigest,
    quietHoursEnabled: settings?.notifications?.quietHoursEnabled ?? defaultSettings.notifications.quietHoursEnabled,
    quietHoursFrom: settings?.notifications?.quietHoursFrom || defaultSettings.notifications.quietHoursFrom,
    quietHoursTo: settings?.notifications?.quietHoursTo || defaultSettings.notifications.quietHoursTo,
    allowUrgentApprovals: settings?.notifications?.allowUrgentApprovals ?? defaultSettings.notifications.allowUrgentApprovals,
    remindApprovalsEvery: settings?.notifications?.remindApprovalsEvery || defaultSettings.notifications.remindApprovalsEvery,
  }));

  useEffect(() => {
    if (settings?.notifications) {
      setNotifState((prev) => ({
        ...prev,
        ...settings.notifications,
      }));
    }
  }, [settings?.notifications]);

  // ==========================================
  // Section 5.3: PREFERENCES STATE
  // ==========================================
  const [prefsState, setPrefsState] = useState(() => ({
    language: settings?.preferences?.language || defaultSettings.preferences.language,
    timeZone: settings?.preferences?.timeZone || defaultSettings.preferences.timeZone,
    dateFormat: settings?.preferences?.dateFormat || defaultSettings.preferences.dateFormat,
    numberFormat: settings?.preferences?.numberFormat || defaultSettings.preferences.numberFormat,
    weekStartsOn: settings?.preferences?.weekStartsOn || defaultSettings.preferences.weekStartsOn,
    defaultLandingPage: settings?.preferences?.defaultLandingPage || defaultSettings.preferences.defaultLandingPage,
    displayDensity: settings?.preferences?.displayDensity || defaultSettings.preferences.displayDensity,
    reduceMotion: settings?.preferences?.reduceMotion ?? defaultSettings.preferences.reduceMotion,
  }));

  useEffect(() => {
    if (settings?.preferences) {
      setPrefsState((prev) => ({
        ...prev,
        ...settings.preferences,
      }));
    }
  }, [settings?.preferences]);

  // ==========================================
  // Section 5.6: PRIVACY & DATA STATE
  // ==========================================
  const [privacyState, setPrivacyState] = useState(() => ({
    showMobileNumber: settings?.privacy?.showMobileNumber ?? defaultSettings.privacy.showMobileNumber,
    showPersonalEmail: settings?.privacy?.showPersonalEmail ?? defaultSettings.privacy.showPersonalEmail,
    showBirthdayCalendar: settings?.privacy?.showBirthdayCalendar ?? defaultSettings.privacy.showBirthdayCalendar,
    showWorkAnniversary: settings?.privacy?.showWorkAnniversary ?? defaultSettings.privacy.showWorkAnniversary,
    exportsHistory: settings?.privacy?.exportsHistory || defaultSettings.privacy.exportsHistory,
  }));

  const [isDeactivateDrawerOpen, setIsDeactivateDrawerOpen] = useState(false);
  const [deactivateReason, setDeactivateReason] = useState('');
  const [deactivateUnderstood, setDeactivateUnderstood] = useState(false);
  const [isSubmittingDeactivation, setIsSubmittingDeactivation] = useState(false);

  useEffect(() => {
    if (settings?.privacy) {
      setPrivacyState((prev) => ({
        ...prev,
        ...settings.privacy,
      }));
    }
  }, [settings?.privacy]);

  // ==========================================
  // DIRTY STATE CALCULATIONS
  // ==========================================
  const isCurrentSectionDirty = (secId) => {
    switch (secId) {
      case 'notif':
        return JSON.stringify(notifState) !== JSON.stringify(settings?.notifications || defaultSettings.notifications);
      case 'prefs':
        return JSON.stringify(prefsState) !== JSON.stringify(settings?.preferences || defaultSettings.preferences);
      case 'privacy':
        return JSON.stringify(privacyState) !== JSON.stringify(settings?.privacy || defaultSettings.privacy);
      default:
        return false;
    }
  };

  const isDirty = isCurrentSectionDirty(activeSection);
  const [isSaving, setIsSaving] = useState(false);

  // Global save handler per section
  const handleSaveSection = async () => {
    setIsSaving(true);
    try {
      if (activeSection === 'notif') {
        await updateSettingsSection('notifications', notifState);
        onTriggerToast?.('Notification preferences saved.');
      } else if (activeSection === 'prefs') {
        await updateSettingsSection('preferences', prefsState);
        onTriggerToast?.('System preferences saved.');
      } else if (activeSection === 'privacy') {
        await updateSettingsSection('privacy', privacyState);
        onTriggerToast?.('Privacy settings saved.');
      }
    } catch (error) {
      onTriggerToast?.(error.message || 'Your settings could not be saved.');
    } finally {
      setIsSaving(false);
    }
  };

  // Reset to defaults / Discard handler per section
  const handleResetSection = () => {
    switch (activeSection) {
      case 'notif':
        setNotifState(settings?.notifications || defaultSettings.notifications);
        break;
      case 'prefs':
        setPrefsState(settings?.preferences || defaultSettings.preferences);
        break;
      case 'privacy':
        setPrivacyState(settings?.privacy || defaultSettings.privacy);
        break;
      default:
        break;
    }
    onTriggerToast?.('Changes discarded.');
  };

  // Export Data Trigger
  const handleTriggerDataExport = async () => {
    try {
      const { user, data } = await apiClient.get('/v1/auth/me');
      const file = new Blob([JSON.stringify(user || data, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(file);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'my-profile.json';
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      const exportsHistory = [
        { id: `EXP-${Date.now()}`, date: new Date().toLocaleDateString('en-IN'), type: 'My profile (JSON)', status: 'Ready', size: `${Math.ceil(file.size / 1024)} KB` },
        ...privacyState.exportsHistory,
      ].slice(0, 10);
      setPrivacyState((prev) => ({ ...prev, exportsHistory }));
      await updateSettingsSection('privacy', { exportsHistory });
    } catch (error) {
      onTriggerToast?.(error.message || 'Your data could not be exported.');
    }
  };

  // Account Deactivation
  const handleDeactivateAccount = async (e) => {
    e.preventDefault();
    if (!deactivateUnderstood) return;
    setIsSubmittingDeactivation(true);
    try {
      const { id } = await apiClient.post('/v1/support/tickets', {
        subject: 'Account deactivation',
        category: 'HR',
        priority: 'High',
        description: `Please deactivate my account. Reason: ${deactivateReason}`,
      });
      setIsDeactivateDrawerOpen(false);
      setDeactivateReason('');
      setDeactivateUnderstood(false);
      onTriggerToast?.(`Your request was sent to HR as ticket ${id}.`);
    } catch (error) {
      onTriggerToast?.(error.message || 'Your request could not be sent.');
    } finally {
      setIsSubmittingDeactivation(false);
    }
  };

  return (
    <div className="flex flex-col gap-3 w-full animate-in fade-in duration-200">
      {/* 2-Column Responsive Layout: Left Menu (220px on >=900px) + Right Content Card */}
      <div className="flex flex-col lg:flex-row gap-3 items-start w-full">
        {/* Settings Navigation Menu */}
        <SettingsMenu
          activeSection={activeSection}
          onSelectSection={navigateSection}
          className="shrink-0"
        />

        {/* Active Section Content Card */}
        <div className="flex-1 w-full min-w-0">
          <Card
            title={SETTINGS_SECTIONS.find((s) => s.id === activeSection)?.label || 'Settings'}
            headerAction={
              activeSection !== 'security' && (
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleResetSection}
                    disabled={!isDirty || isSaving}
                    className="px-3 py-1.5 rounded-xl bg-surface2 text-muted hover:text-ink text-[12px] font-semibold transition-colors disabled:opacity-40 disabled:cursor-not-allowed flex items-center gap-1.5"
                  >
                    <RotateCcw size={13} />
                    <span>Discard</span>
                  </button>

                  <button
                    type="button"
                    onClick={handleSaveSection}
                    disabled={!isDirty || isSaving}
                    className="px-4 py-1.5 rounded-xl font-display font-bold text-[12px] shadow-sm transition-all flex items-center gap-1.5 disabled:opacity-40 disabled:cursor-not-allowed"
                    style={{
                      backgroundColor: 'var(--accent)',
                      color: 'var(--on-accent)',
                      borderRadius: 'var(--radius)',
                    }}
                  >
                    <Save size={13} />
                    <span>{isSaving ? 'Saving…' : 'Save changes'}</span>
                  </button>
                </div>
              )
            }
          >
            {activeSection === 'security' && <Security />}

            {/* ---------------------------------------------------- */}
            {/* 5.2 NOTIFICATIONS SECTION */}
            {/* ---------------------------------------------------- */}
            {activeSection === 'notif' && (
              <div className="flex flex-col gap-6 w-full">
                {/* Preference Matrix */}
                <div className="flex flex-col gap-2">
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <span className="text-[13px] font-display font-bold text-ink">
                      Notification channels by category
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        onSendTestNotification?.();
                        onTriggerToast?.('Test notification delivered to drawer.');
                      }}
                      className="px-3 py-1.5 rounded-xl bg-surface2 text-muted hover:text-ink border border-line text-[12px] font-semibold transition-colors flex items-center gap-1.5"
                    >
                      <Send size={13} className="text-accent" />
                      <span>Send test notification</span>
                    </button>
                  </div>
                  <PreferenceMatrix
                    matrix={notifState.preferenceMatrix}
                    onChange={(updated) => setNotifState((prev) => ({ ...prev, preferenceMatrix: updated }))}
                  />
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {/* Email Digest */}
                  <div className="p-4 rounded-xl bg-surface/40 border border-line flex flex-col gap-2">
                    <label className="text-[13px] font-bold text-ink font-display" htmlFor="emailDigest">
                      Executive email digest
                    </label>
                    <p className="text-[12px] text-muted">
                      Receive an aggregated email summary of pending manager actions and team roster highlights.
                    </p>
                    <select
                      id="emailDigest"
                      value={notifState.emailDigest}
                      onChange={(e) => setNotifState((prev) => ({ ...prev, emailDigest: e.target.value }))}
                      className="mt-1 w-full bg-surface2 border border-line rounded-xl px-3 py-2 text-[12.5px] text-ink focus:outline-none focus:border-accent"
                    >
                      <option value="Instant">Instant (per notification)</option>
                      <option value="Daily at 9:00 AM">Daily at 9:00 AM IST</option>
                      <option value="Weekly on Monday">Weekly on Monday at 9:00 AM IST</option>
                    </select>
                  </div>

                  {/* Approval Reminders */}
                  <div className="p-4 rounded-xl bg-surface/40 border border-line flex flex-col gap-2">
                    <label className="text-[13px] font-bold text-ink font-display" htmlFor="remindApprovals">
                      Pending approval reminders
                    </label>
                    <p className="text-[12px] text-muted">
                      Frequency to ping you when team leave, attendance, or reimbursement requests remain pending.
                    </p>
                    <select
                      id="remindApprovals"
                      value={notifState.remindApprovalsEvery}
                      onChange={(e) => setNotifState((prev) => ({ ...prev, remindApprovalsEvery: e.target.value }))}
                      className="mt-1 w-full bg-surface2 border border-line rounded-xl px-3 py-2 text-[12.5px] text-ink focus:outline-none focus:border-accent"
                    >
                      <option value="4 hours">Every 4 hours</option>
                      <option value="Daily">Daily summary</option>
                      <option value="Off">Off (no auto-reminders)</option>
                    </select>
                  </div>
                </div>

                {/* Quiet Hours Card */}
                <div className="p-4 rounded-xl bg-surface/40 border border-line flex flex-col gap-3">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <Clock size={16} className="text-accent" />
                      <span className="font-display font-bold text-[13.5px] text-ink">
                        Quiet hours
                      </span>
                    </div>
                    <Switch
                      checked={notifState.quietHoursEnabled}
                      onChange={(val) => setNotifState((prev) => ({ ...prev, quietHoursEnabled: val }))}
                      aria-label="Toggle quiet hours"
                    />
                  </div>

                  <p className="text-[12px] text-muted">
                    Mute sound and banner alerts outside of standard working hours.
                  </p>

                  <div className="flex items-center gap-4 flex-wrap pt-1">
                    <div className="flex items-center gap-2">
                      <label htmlFor="quietFrom" className="text-[12px] font-semibold text-muted">From:</label>
                      <input
                        id="quietFrom"
                        type="time"
                        value={notifState.quietHoursFrom}
                        disabled={!notifState.quietHoursEnabled}
                        onChange={(e) => setNotifState((prev) => ({ ...prev, quietHoursFrom: e.target.value }))}
                        className="bg-surface2 border border-line rounded-lg px-2.5 py-1 text-[12px] text-ink focus:outline-none focus:border-accent disabled:opacity-40"
                      />
                    </div>

                    <div className="flex items-center gap-2">
                      <label htmlFor="quietTo" className="text-[12px] font-semibold text-muted">To:</label>
                      <input
                        id="quietTo"
                        type="time"
                        value={notifState.quietHoursTo}
                        disabled={!notifState.quietHoursEnabled}
                        onChange={(e) => setNotifState((prev) => ({ ...prev, quietHoursTo: e.target.value }))}
                        className="bg-surface2 border border-line rounded-lg px-2.5 py-1 text-[12px] text-ink focus:outline-none focus:border-accent disabled:opacity-40"
                      />
                    </div>

                    <label className="flex items-center gap-2 text-[12px] text-ink select-none cursor-pointer ml-auto">
                      <input
                        type="checkbox"
                        checked={notifState.allowUrgentApprovals}
                        disabled={!notifState.quietHoursEnabled}
                        onChange={(e) => setNotifState((prev) => ({ ...prev, allowUrgentApprovals: e.target.checked }))}
                        className="rounded border-line bg-surface2 text-accent focus:ring-accent"
                      />
                      <span>Allow urgent approvals to break through</span>
                    </label>
                  </div>
                </div>
              </div>
            )}

            {/* ---------------------------------------------------- */}
            {/* 5.3 PREFERENCES SECTION */}
            {/* ---------------------------------------------------- */}
            {activeSection === 'prefs' && (
              <div className="flex flex-col gap-6 w-full">
                <AppearanceSettings onSaved={(_saved, msg) => onTriggerToast?.(msg)} />
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {/* Language */}
                  <div className="p-4 rounded-xl bg-surface/40 border border-line flex flex-col gap-2">
                    <label className="text-[13px] font-bold text-ink font-display" htmlFor="language">
                      Interface language
                    </label>
                    <select
                      id="language"
                      value={prefsState.language}
                      onChange={(e) => setPrefsState((prev) => ({ ...prev, language: e.target.value }))}
                      className="w-full bg-surface2 border border-line rounded-xl px-3 py-2 text-[12.5px] text-ink focus:outline-none focus:border-accent"
                    >
                      <option value="English">English (India)</option>
                      <option value="Hindi" disabled>Hindi · Coming soon</option>
                      <option value="Telugu" disabled>Telugu · Coming soon</option>
                    </select>
                    <div className="flex gap-2 pt-1">
                      <Tag tone="accent">English Active</Tag>
                      <span className="text-[11px] text-muted flex items-center">Hindi & Telugu regional packs coming soon</span>
                    </div>
                  </div>

                  {/* Time Zone (Locked) */}
                  <div className="p-4 rounded-xl bg-surface/40 border border-line flex flex-col gap-2">
                    <div className="flex items-center justify-between">
                      <label className="text-[13px] font-bold text-ink font-display" htmlFor="timeZone">
                        System time zone
                      </label>
                      <span className="flex items-center gap-1 text-[11px] text-muted">
                        <Lock size={11} /> Locked to work location
                      </span>
                    </div>
                    <input
                      id="timeZone"
                      type="text"
                      readOnly
                      value={prefsState.timeZone}
                      className="w-full bg-surface2/50 border border-line rounded-xl px-3 py-2 text-[12.5px] text-muted cursor-not-allowed font-mono"
                    />
                    <span className="text-[11px] text-muted">India Standard Time (UTC+5:30) applies to all roster and punch calculations.</span>
                  </div>

                  {/* Date Format */}
                  <div className="p-4 rounded-xl bg-surface/40 border border-line flex flex-col gap-2">
                    <label className="text-[13px] font-bold text-ink font-display" htmlFor="dateFormat">
                      Date format
                    </label>
                    <select
                      id="dateFormat"
                      value={prefsState.dateFormat}
                      onChange={(e) => setPrefsState((prev) => ({ ...prev, dateFormat: e.target.value }))}
                      className="w-full bg-surface2 border border-line rounded-xl px-3 py-2 text-[12.5px] text-ink focus:outline-none focus:border-accent"
                    >
                      <option value="6 Nov 2026">6 Nov 2026 (DD Mon YYYY)</option>
                      <option value="06/11/2026">06/11/2026 (DD/MM/YYYY)</option>
                      <option value="2026-11-06">2026-11-06 (ISO YYYY-MM-DD)</option>
                    </select>
                    <span className="text-[11px] text-muted">Applied across leave logs, shifts and export tables.</span>
                  </div>

                  {/* Number Format */}
                  <div className="p-4 rounded-xl bg-surface/40 border border-line flex flex-col gap-2">
                    <label className="text-[13px] font-bold text-ink font-display" htmlFor="numberFormat">
                      Number & Currency formatting
                    </label>
                    <select
                      id="numberFormat"
                      value={prefsState.numberFormat}
                      onChange={(e) => setPrefsState((prev) => ({ ...prev, numberFormat: e.target.value }))}
                      className="w-full bg-surface2 border border-line rounded-xl px-3 py-2 text-[12.5px] text-ink focus:outline-none focus:border-accent"
                    >
                      <option value="Indian lakh/crore">Indian lakh / crore (₹ 12,50,000)</option>
                      <option value="International">International (₹ 1,250,000)</option>
                    </select>
                    <span className="text-[11px] text-muted">Determines thousand separator grouping in payroll analytics.</span>
                  </div>

                  {/* Week Starts On */}
                  <div className="p-4 rounded-xl bg-surface/40 border border-line flex flex-col gap-2">
                    <label className="text-[13px] font-bold text-ink font-display" htmlFor="weekStartsOn">
                      Week starts on
                    </label>
                    <select
                      id="weekStartsOn"
                      value={prefsState.weekStartsOn}
                      onChange={(e) => setPrefsState((prev) => ({ ...prev, weekStartsOn: e.target.value }))}
                      className="w-full bg-surface2 border border-line rounded-xl px-3 py-2 text-[12.5px] text-ink focus:outline-none focus:border-accent"
                    >
                      <option value="Monday">Monday (Standard Indian Workweek)</option>
                      <option value="Sunday">Sunday</option>
                    </select>
                  </div>

                  {/* Default Landing Page */}
                  <div className="p-4 rounded-xl bg-surface/40 border border-line flex flex-col gap-2">
                    <label className="text-[13px] font-bold text-ink font-display" htmlFor="defaultLanding">
                      Default landing page
                    </label>
                    <select
                      id="defaultLanding"
                      value={prefsState.defaultLandingPage}
                      onChange={(e) => setPrefsState((prev) => ({ ...prev, defaultLandingPage: e.target.value }))}
                      className="w-full bg-surface2 border border-line rounded-xl px-3 py-2 text-[12.5px] text-ink focus:outline-none focus:border-accent"
                    >
                      <option value="Overview">Overview (/manager/dashboard)</option>
                      <option value="Leave Requests">Leave Requests (/manager/leave)</option>
                      <option value="Attendance">Attendance (/manager/attendance)</option>
                      <option value="Performance">Performance (/manager/performance)</option>
                    </select>
                  </div>
                </div>

                {/* Display Density & Motion */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="p-4 rounded-xl bg-surface/40 border border-line flex items-center justify-between">
                    <div className="flex flex-col gap-0.5">
                      <span className="font-display font-bold text-[13.5px] text-ink">
                        Display density
                      </span>
                      <span className="text-[12px] text-muted">
                        Switches component paddings between Comfortable (20px) and Compact (12px).
                      </span>
                    </div>

                    <div className="flex items-center gap-1 bg-surface2 p-1 rounded-xl border border-line text-[12px]">
                      <button
                        type="button"
                        onClick={() => setPrefsState((prev) => ({ ...prev, displayDensity: 'Comfortable' }))}
                        className={`px-2.5 py-1 rounded-lg font-medium transition-colors ${
                          prefsState.displayDensity === 'Comfortable'
                            ? 'bg-accent text-on-accent font-bold'
                            : 'text-muted hover:text-ink'
                        }`}
                      >
                        Comfortable
                      </button>
                      <button
                        type="button"
                        onClick={() => setPrefsState((prev) => ({ ...prev, displayDensity: 'Compact' }))}
                        className={`px-2.5 py-1 rounded-lg font-medium transition-colors ${
                          prefsState.displayDensity === 'Compact'
                            ? 'bg-accent text-on-accent font-bold'
                            : 'text-muted hover:text-ink'
                        }`}
                      >
                        Compact
                      </button>
                    </div>
                  </div>

                  <div className="p-4 rounded-xl bg-surface/40 border border-line flex items-center justify-between">
                    <div className="flex flex-col gap-0.5">
                      <span className="font-display font-bold text-[13.5px] text-ink">
                        Reduce motion
                      </span>
                      <span className="text-[12px] text-muted">
                        Disable interface slide-in and pulse animations.
                      </span>
                    </div>
                    <Switch
                      checked={prefsState.reduceMotion}
                      onChange={(val) => setPrefsState((prev) => ({ ...prev, reduceMotion: val }))}
                      aria-label="Toggle reduced motion"
                    />
                  </div>
                </div>

                {/* Theme Switcher Row */}
                <div className="p-4 rounded-xl bg-surface/40 border border-line flex items-center justify-between gap-3">
                  <div className="flex flex-col gap-0.5">
                    <span className="font-display font-bold text-[13.5px] text-ink">
                      Theme
                    </span>
                    <span className="text-[12px] text-muted">
                      Switch between Dark and Light modes across all HRMS dashboards
                    </span>
                  </div>
                  <ThemeToggleButton />
                </div>
              </div>
            )}

            {/* ---------------------------------------------------- */}
            {/* 5.4 PRIVACY & DATA */}
            {/* ---------------------------------------------------- */}
            {activeSection === 'privacy' && (
              <div className="flex flex-col gap-6 w-full">
                {/* Profile Visibility to Team */}
                <div className="flex flex-col gap-3">
                  <span className="font-display font-bold text-[14px] text-ink">
                    Team profile visibility
                  </span>
                  <p className="text-[12px] text-muted">
                    Configure which non-essential personal identifiers direct and indirect reports can view in the organization directory.
                  </p>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="p-4 rounded-xl bg-surface/40 border border-line flex items-center justify-between">
                      <div className="flex flex-col gap-0.5">
                        <span className="text-[13px] font-semibold text-ink">Show mobile number</span>
                        <span className="text-[11.5px] text-muted">Visible on manager profile card</span>
                      </div>
                      <Switch
                        checked={privacyState.showMobileNumber}
                        onChange={(val) => setPrivacyState((prev) => ({ ...prev, showMobileNumber: val }))}
                        aria-label="Toggle show mobile number"
                      />
                    </div>

                    <div className="p-4 rounded-xl bg-surface/40 border border-line flex items-center justify-between">
                      <div className="flex flex-col gap-0.5">
                        <span className="text-[13px] font-semibold text-ink">Show personal email</span>
                        <span className="text-[11.5px] text-muted">Secondary backup email address</span>
                      </div>
                      <Switch
                        checked={privacyState.showPersonalEmail}
                        onChange={(val) => setPrivacyState((prev) => ({ ...prev, showPersonalEmail: val }))}
                        aria-label="Toggle show personal email"
                      />
                    </div>

                    <div className="p-4 rounded-xl bg-surface/40 border border-line flex items-center justify-between">
                      <div className="flex flex-col gap-0.5">
                        <span className="text-[13px] font-semibold text-ink">Show birthday on calendar</span>
                        <span className="text-[11.5px] text-muted">Celebrated in announcements stream</span>
                      </div>
                      <Switch
                        checked={privacyState.showBirthdayCalendar}
                        onChange={(val) => setPrivacyState((prev) => ({ ...prev, showBirthdayCalendar: val }))}
                        aria-label="Toggle show birthday"
                      />
                    </div>

                    <div className="p-4 rounded-xl bg-surface/40 border border-line flex items-center justify-between">
                      <div className="flex flex-col gap-0.5">
                        <span className="text-[13px] font-semibold text-ink">Show work anniversary</span>
                        <span className="text-[11.5px] text-muted">Milestone badge on team dashboard</span>
                      </div>
                      <Switch
                        checked={privacyState.showWorkAnniversary}
                        onChange={(val) => setPrivacyState((prev) => ({ ...prev, showWorkAnniversary: val }))}
                        aria-label="Toggle show work anniversary"
                      />
                    </div>
                  </div>
                </div>

                {/* Download My Data Card */}
                <div className="p-4 rounded-xl bg-surface/40 border border-line flex flex-col gap-3">
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <div className="flex flex-col gap-0.5">
                      <span className="font-display font-bold text-[14px] text-ink">
                        Download my managerial data archive
                      </span>
                      <span className="text-[12px] text-muted">
                        Export an encrypted machine-readable archive of your approvals history, 1:1 notes, and audit logs.
                      </span>
                    </div>

                    <button
                      type="button"
                      onClick={handleTriggerDataExport}
                      className="px-3.5 py-2 rounded-xl bg-surface2 text-ink border border-line hover:border-accent text-[12px] font-semibold transition-colors flex items-center gap-1.5"
                    >
                      <Download size={14} className="text-accent" />
                      <span>Download my data</span>
                    </button>
                  </div>

                  {/* Past Exports Table */}
                  <div className="overflow-x-auto w-full rounded-xl border border-line/60 bg-surface/30 mt-2">
                    <table className="w-full border-collapse text-left min-w-[500px] text-[12px]">
                      <thead>
                        <tr className="border-b border-line bg-surface2/50 text-[10.5px] font-bold uppercase tracking-wider text-muted font-mono">
                          <th className="py-2.5 px-3">Export ID</th>
                          <th className="py-2.5 px-3">Date</th>
                          <th className="py-2.5 px-3">Archive Type</th>
                          <th className="py-2.5 px-3 font-mono">Size</th>
                          <th className="py-2.5 px-3 text-right">Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line/30">
                        {privacyState.exportsHistory.map((exp) => (
                          <tr key={exp.id} className="hover:bg-surface2/30 transition-colors">
                            <td className="py-2.5 px-3 font-mono text-ink font-semibold">{exp.id}</td>
                            <td className="py-2.5 px-3 text-muted">{exp.date}</td>
                            <td className="py-2.5 px-3 text-ink">{exp.type}</td>
                            <td className="py-2.5 px-3 font-mono text-muted">{exp.size}</td>
                            <td className="py-2.5 px-3 text-right">
                              <StatusPill
                                status={exp.status === 'Completed' ? 'approved' : 'pending'}
                                text={exp.status}
                              />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                {/* Danger Area Card (bad-coloured border, 1px, no glow) */}
                <div className="p-4 rounded-xl bg-surface/40 border border-bad/40 flex items-center justify-between gap-4 flex-wrap">
                  <div className="flex flex-col gap-0.5">
                    <span className="font-display font-bold text-[14px] text-bad flex items-center gap-2">
                      <AlertTriangle size={15} />
                      Danger Area
                    </span>
                    <span className="text-[12px] text-muted max-w-[60ch]">
                      Request deactivation of your managerial account. Requires verification and manual sign-off by HR Operations.
                    </span>
                  </div>

                  <button
                    type="button"
                    onClick={() => {
                      setDeactivateReason('');
                      setDeactivateUnderstood(false);
                      setIsDeactivateDrawerOpen(true);
                    }}
                    className="px-3.5 py-2 rounded-xl bg-bad/10 text-bad border border-bad/30 hover:bg-bad/20 text-[12px] font-semibold transition-colors"
                  >
                    Request account deactivation
                  </button>
                </div>
              </div>
            )}
          </Card>
        </div>
      </div>

      {/* ==================================================== */}
      {/* ACCOUNT DEACTIVATION DRAWER */}
      {/* ==================================================== */}
      <Drawer
        isOpen={isDeactivateDrawerOpen}
        onClose={() => setIsDeactivateDrawerOpen(false)}
        title="Request Account Deactivation"
        width="440px"
      >
        <form onSubmit={handleDeactivateAccount} className="flex flex-col gap-4 text-[13px]">
          <div className="p-3.5 rounded-xl bg-bad/10 border border-bad/30 text-bad text-[12px] flex items-start gap-2.5">
            <AlertTriangle size={16} className="shrink-0 mt-0.5" />
            <span>
              Account deactivation will immediately revoke your managerial approvals access and trigger an organizational reassignment for your team.
            </span>
          </div>

          <div className="flex flex-col gap-1.5">
            <label htmlFor="deactReason" className="font-semibold text-ink">
              Reason for deactivation request <span className="text-bad">*</span>
            </label>
            <textarea
              id="deactReason"
              required
              rows={3}
              value={deactivateReason}
              onChange={(e) => setDeactivateReason(e.target.value)}
              placeholder="e.g., Transitioning to non-managerial consulting role..."
              className="bg-surface2 border border-line rounded-xl p-3 text-[12.5px] text-ink focus:outline-none focus:border-accent"
            />
          </div>

          <label className="flex items-start gap-2.5 text-[12px] text-ink cursor-pointer pt-1 select-none">
            <input
              type="checkbox"
              checked={deactivateUnderstood}
              onChange={(e) => setDeactivateUnderstood(e.target.checked)}
              className="rounded border-line bg-surface2 text-accent focus:ring-accent mt-0.5"
            />
            <span>I understand HR Operations will review this request and contact me via registered work email.</span>
          </label>

          <div className="flex justify-end gap-2 pt-4 border-t border-line">
            <button
              type="button"
              onClick={() => setIsDeactivateDrawerOpen(false)}
              className="px-4 py-2 rounded-xl bg-surface2 text-muted hover:text-ink text-[12.5px] font-semibold"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={!deactivateUnderstood || !deactivateReason.trim() || isSubmittingDeactivation}
              className="px-4 py-2 rounded-xl bg-bad text-white font-display font-bold text-[12.5px] disabled:opacity-40 disabled:cursor-not-allowed transition-opacity"
            >
              {isSubmittingDeactivation ? 'Submitting…' : 'Submit deactivation request'}
            </button>
          </div>
        </form>
      </Drawer>

      {/* ==================================================== */}
      {/* UNSAVED CHANGES CONFIRMATION DRAWER */}
      {/* ==================================================== */}
      <Drawer
        isOpen={isUnsavedDrawerOpen}
        onClose={() => setIsUnsavedDrawerOpen(false)}
        title="Unsaved Changes"
        width="380px"
      >
        <div className="flex flex-col gap-4 text-[13px]">
          <p className="text-muted">
            You have unsaved changes in this settings section. If you switch sections now, your changes will be discarded.
          </p>

          <div className="flex justify-end gap-2 pt-3 border-t border-line">
            <button
              type="button"
              onClick={() => setIsUnsavedDrawerOpen(false)}
              className="px-4 py-2 rounded-xl bg-surface2 text-ink text-[12.5px] font-semibold"
            >
              Keep editing
            </button>
            <button
              type="button"
              onClick={() => {
                setIsUnsavedDrawerOpen(false);
                handleResetSection();
                if (pendingSection) {
                  navigateSection(pendingSection, true);
                  setPendingSection(null);
                }
              }}
              className="px-4 py-2 rounded-xl bg-bad/15 text-bad border border-bad/30 hover:bg-bad/25 text-[12.5px] font-semibold"
            >
              Discard and leave
            </button>
          </div>
        </div>
      </Drawer>
    </div>
  );
}

