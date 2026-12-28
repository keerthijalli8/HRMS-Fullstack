// src/pages/Settings.jsx
// Employee Settings module: UI preferences, notification alerts, security & sessions, and GPS privacy controls.

import React, { useState, useEffect } from 'react';
import {
  Sliders,
  Bell,
  Shield,
  MapPin,
  Lock,
  Smartphone,
  Laptop,
  Monitor,
  Download,
  RefreshCw,
  Check,
  AlertTriangle,
  Key,
  Eye,
  EyeOff,
  Trash2,
  Clock,
  Sparkles,
  Save,
  ShieldCheck,
  Radio,
  FileText
} from 'lucide-react';
import { useAuth } from '../../../auth/AuthContext.jsx';
import { useToast } from '../context/ToastContext.jsx';
import { Card } from '../components/Card.jsx';
import { Tabs } from '../components/Tabs.jsx';
import { Switch } from '../components/Switch.jsx';
import { PrimaryButton, SecondaryButton } from '../components/Buttons.jsx';
import { StatusPill } from '../components/StatusPill.jsx';
import { Tag } from '../components/Tag.jsx';
import Security from '../../../shared/Security.jsx';
import { hasBackendSession } from '../../../api/index.js';
import { ThemeToggleButton } from '../../../components/ThemeToggleButton.jsx';
import { AppearanceSettings } from '../../../components/AppearanceSettings.jsx';
import { useTheme } from '../../../context/ThemeContext.jsx';
import { settingsService, DEFAULT_SETTINGS } from '../services/settingsService.js';
import { INITIAL_EMPLOYEE } from '../data/employee.js';

export function Settings() {
  const { user } = useAuth();
  const { showToast } = useToast();
  const { theme } = useTheme();

  const [activeTab, setActiveTab] = useState('preferences');
  const [settings, setSettings] = useState(() => settingsService.getSettings());
  const [hasChanges, setHasChanges] = useState(false);

  // Hydrate settings from backend on mount
  useEffect(() => {
    let active = true;
    settingsService.fetchSettingsFromServer().then((loaded) => {
      if (active && loaded) {
        setSettings(loaded);
      }
    });
    return () => { active = false; };
  }, []);

  // Apply density on initial mount if saved
  useEffect(() => {
    if (settings.density) {
      settingsService.applyDensity(settings.density);
    }
  }, [settings.density]);

  const updateSetting = (key, value) => {
    setSettings(prev => {
      const next = { ...prev, [key]: value };
      if (key === 'density') {
        settingsService.applyDensity(value);
      }
      return next;
    });
    setHasChanges(true);
  };

  const handleSaveSettings = () => {
    settingsService.saveSettings(settings);
    setHasChanges(false);
    showToast({
      title: 'Settings saved',
      message: 'Your preferences have been updated successfully.',
      variant: 'good'
    });
  };

  const handleResetSettings = () => {
    const defaults = settingsService.resetSettings();
    setSettings(defaults);
    setHasChanges(false);
    showToast({
      title: 'Preferences reset',
      message: 'All settings returned to enterprise default values.',
      variant: 'info'
    });
  };

  // Export Data Package Handler
  const handleExportData = () => {
    settingsService.exportDataPackage(user);
    showToast({
      title: 'Export initiated',
      message: 'Your personal HR audit data package has been downloaded.',
      variant: 'good'
    });
  };

  const tabs = [
    { id: 'preferences', label: 'Preferences & Display' },
    { id: 'notifications', label: 'Notifications & Alerts' },
    { id: 'security', label: 'Security & Sessions' },
    { id: 'privacy', label: 'GPS & Privacy' }
  ];

  return (
    <div className="flex flex-col gap-6">
      {/* Top Banner / Tab Selector */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 pb-2 border-b border-line/30">
        <div>
          <Tabs tabs={tabs} activeTab={activeTab} onChange={setActiveTab} />
        </div>
        <div className="flex items-center gap-2">
          {hasChanges && (
            <span className="text-[11px] text-warn font-medium flex items-center gap-1.5 animate-pulse">
              <span className="w-2 h-2 rounded-full bg-warn" />
              Unsaved changes
            </span>
          )}
          <SecondaryButton onClick={handleResetSettings} className="text-[12px] py-1.5 px-3">
            <RefreshCw className="w-3.5 h-3.5 mr-1.5" />
            Reset Defaults
          </SecondaryButton>
          <PrimaryButton onClick={handleSaveSettings} disabled={!hasChanges} className="text-[12px] py-1.5 px-4">
            <Save className="w-3.5 h-3.5 mr-1.5" />
            Save Changes
          </PrimaryButton>
        </div>
      </div>

      {/* ========================================================================= */}
      {/* TAB 1: PREFERENCES & DISPLAY */}
      {/* ========================================================================= */}
      {activeTab === 'preferences' && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
          {/* Layout Density & Theme */}
          <Card
            title="Interface & Density"
            subtext="Configure workspace ergonomics and component padding."
          >
            <div className="flex flex-col gap-5 pt-1">
              <div>
                <label className="text-[12px] uppercase font-bold text-muted tracking-wider block mb-2">
                  Display Density Mode
                </label>
                <div className="grid grid-cols-2 gap-3">
                  <button
                    type="button"
                    onClick={() => updateSetting('density', 'normal')}
                    className={`p-3.5 rounded-tpl border text-left transition-all ${
                      settings.density === 'normal'
                        ? 'border-accent bg-accent/10 shadow-sm'
                        : 'border-line bg-surface2/40 hover:bg-surface2'
                    }`}
                  >
                    <div className="flex items-center justify-between mb-1">
                      <span className="font-semibold text-[13px] text-ink">Normal (Default)</span>
                      {settings.density === 'normal' && <Check className="w-4 h-4 text-accent" />}
                    </div>
                    <p className="text-[11px] text-muted leading-relaxed">
                      Generous padding (20px), ideal for desktop monitors and standard touchpads.
                    </p>
                  </button>

                  <button
                    type="button"
                    onClick={() => updateSetting('density', 'compact')}
                    className={`p-3.5 rounded-tpl border text-left transition-all ${
                      settings.density === 'compact'
                        ? 'border-accent bg-accent/10 shadow-sm'
                        : 'border-line bg-surface2/40 hover:bg-surface2'
                    }`}
                  >
                    <div className="flex items-center justify-between mb-1">
                      <span className="font-semibold text-[13px] text-ink">Compact Mode</span>
                      {settings.density === 'compact' && <Check className="w-4 h-4 text-accent" />}
                    </div>
                    <p className="text-[11px] text-muted leading-relaxed">
                      Tighter density (12px pad, 10px gap), maximizing viewable data rows on laptops.
                    </p>
                  </button>
                </div>
              </div>

              {/* Theme Switcher */}
              <AppearanceSettings onSaved={(_saved, msg) => showToast?.(msg)} />

              {/* Default Landing Page */}
              <div>
                <label className="text-[12px] uppercase font-bold text-muted tracking-wider block mb-1.5">
                  Default Landing Page
                </label>
                <select
                  value={settings.defaultLanding}
                  onChange={(e) => updateSetting('defaultLanding', e.target.value)}
                  className="w-full bg-surface2 border border-line rounded-tpl px-3.5 py-2.5 text-[13px] text-ink focus:outline-none focus:border-accent"
                >
                  <option value="/">Overview (Dashboard Home)</option>
                  <option value="/attendance">My Attendance (Live Clock & History)</option>
                  <option value="/tasks">My Tasks & Deliverables</option>
                </select>
              </div>
            </div>
          </Card>

          {/* Regional & Formatting */}
          <Card
            title="Regional & Formatting"
            subtext="Numbering standards, calendar preferences, and time displays."
          >
            <div className="flex flex-col gap-4 pt-1">
              {/* Date Format */}
              <div>
                <label className="text-[12px] uppercase font-bold text-muted tracking-wider block mb-1.5">
                  Date Format
                </label>
                <select
                  value={settings.dateFormat}
                  onChange={(e) => updateSetting('dateFormat', e.target.value)}
                  className="w-full bg-surface2 border border-line rounded-tpl px-3.5 py-2.5 text-[13px] text-ink focus:outline-none focus:border-accent"
                >
                  <option value="DD MMM YYYY">6 Nov 2026 (Monsoon Standard)</option>
                  <option value="YYYY-MM-DD">2026-11-06 (ISO 8601)</option>
                  <option value="DD/MM/YYYY">06/11/2026 (Indian Standard)</option>
                </select>
              </div>

              {/* Time Format */}
              <div>
                <label className="text-[12px] uppercase font-bold text-muted tracking-wider block mb-1.5">
                  Time Display Format
                </label>
                <div className="grid grid-cols-2 gap-3">
                  <button
                    type="button"
                    onClick={() => updateSetting('timeFormat', '12h')}
                    className={`p-2.5 rounded-tpl border text-center text-[12px] font-medium transition-colors ${
                      settings.timeFormat === '12h'
                        ? 'border-accent bg-accent/10 text-accent font-semibold'
                        : 'border-line bg-surface2 text-muted hover:text-ink'
                    }`}
                  >
                    12-Hour (09:30:14 AM)
                  </button>
                  <button
                    type="button"
                    onClick={() => updateSetting('timeFormat', '24h')}
                    className={`p-2.5 rounded-tpl border text-center text-[12px] font-medium transition-colors ${
                      settings.timeFormat === '24h'
                        ? 'border-accent bg-accent/10 text-accent font-semibold'
                        : 'border-line bg-surface2 text-muted hover:text-ink'
                    }`}
                  >
                    24-Hour (09:30:14)
                  </button>
                </div>
              </div>

              {/* Currency Display */}
              <div>
                <label className="text-[12px] uppercase font-bold text-muted tracking-wider block mb-1.5">
                  Currency & Number System
                </label>
                <select
                  value={settings.currencyDisplay}
                  onChange={(e) => updateSetting('currencyDisplay', e.target.value)}
                  className="w-full bg-surface2 border border-line rounded-tpl px-3.5 py-2.5 text-[13px] text-ink focus:outline-none focus:border-accent"
                >
                  <option value="lakhs">Indian Rupee (Lakhs & Crores · ₹15.90 L)</option>
                  <option value="standard">Indian Rupee (Standard Millions · ₹1,590,000)</option>
                </select>
              </div>

              {/* Timezone (Locked) */}
              <div>
                <div className="flex items-center justify-between mb-1.5">
                  <label className="text-[12px] uppercase font-bold text-muted tracking-wider">
                    Company Timezone
                  </label>
                  <span className="text-[11px] text-muted flex items-center gap-1">
                    <Lock className="w-3 h-3 text-muted/70" /> Enterprise Policy
                  </span>
                </div>
                <div className="px-3.5 py-2.5 rounded-tpl bg-surface2/50 border border-line text-[13px] text-muted font-mono flex items-center justify-between">
                  <span>{settings.timezone}</span>
                  <Tag text="Fixed" color="info" />
                </div>
              </div>
            </div>
          </Card>
        </div>
      )}

      {/* ========================================================================= */}
      {/* TAB 2: NOTIFICATIONS & ALERTS */}
      {/* ========================================================================= */}
      {activeTab === 'notifications' && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
          {/* Email Notifications */}
          <Card
            title="Email Notifications"
            subtext={`Sent to work mailbox (${user?.email || (hasBackendSession() ? 'your work email' : INITIAL_EMPLOYEE.workEmail)})`}
          >
            <div className="flex flex-col divide-y divide-line/30 pt-1">
              <div className="py-3 flex items-center justify-between gap-4">
                <div>
                  <p className="text-[13px] font-semibold text-ink">Monthly Payslip Dispatch</p>
                  <p className="text-[11px] text-muted">Receive encrypted PDF copy upon month-end payroll locking.</p>
                </div>
                <Switch
                  checked={settings.emailPayslip}
                  onChange={(val) => updateSetting('emailPayslip', val)}
                />
              </div>

              <div className="py-3 flex items-center justify-between gap-4">
                <div>
                  <p className="text-[13px] font-semibold text-ink">Leave Status Approvals</p>
                  <p className="text-[11px] text-muted">Instant alert when your manager approves or rejects leave.</p>
                </div>
                <Switch
                  checked={settings.emailLeaveStatus}
                  onChange={(val) => updateSetting('emailLeaveStatus', val)}
                />
              </div>

              <div className="py-3 flex items-center justify-between gap-4">
                <div>
                  <p className="text-[13px] font-semibold text-ink">Shift & Roster Changes</p>
                  <p className="text-[11px] text-muted">Notifies when weekly roster is published or swaps are approved.</p>
                </div>
                <Switch
                  checked={settings.emailShiftUpdates}
                  onChange={(val) => updateSetting('emailShiftUpdates', val)}
                />
              </div>

              <div className="py-3 flex items-center justify-between gap-4">
                <div>
                  <p className="text-[13px] font-semibold text-ink">Task Deadlines & Assignments</p>
                  <p className="text-[11px] text-muted">Reminders 24 hours prior to impending sprint milestones.</p>
                </div>
                <Switch
                  checked={settings.emailTaskReminders}
                  onChange={(val) => updateSetting('emailTaskReminders', val)}
                />
              </div>

              <div className="py-3 flex items-center justify-between gap-4">
                <div>
                  <p className="text-[13px] font-semibold text-ink">Company Broadcasts</p>
                  <p className="text-[11px] text-muted">Important policy, holiday, and HR announcements.</p>
                </div>
                <Switch
                  checked={settings.emailAnnouncements}
                  onChange={(val) => updateSetting('emailAnnouncements', val)}
                />
              </div>
            </div>
          </Card>

          {/* In-App & Desk Alerts */}
          <Card
            title="In-App & Punch Reminders"
            subtext="Timely alerts during your active work shift."
          >
            <div className="flex flex-col divide-y divide-line/30 pt-1">
              <div className="py-3 flex items-center justify-between gap-4">
                <div>
                  <p className="text-[13px] font-semibold text-ink">Morning Punch-in Prompt</p>
                  <p className="text-[11px] text-muted">Displays notification at 9:15 AM (15m before General shift starts).</p>
                </div>
                <Switch
                  checked={settings.inAppPunchReminders}
                  onChange={(val) => updateSetting('inAppPunchReminders', val)}
                />
              </div>

              <div className="py-3 flex items-center justify-between gap-4">
                <div>
                  <p className="text-[13px] font-semibold text-ink">Break Threshold Warning</p>
                  <p className="text-[11px] text-muted">Alerts when accumulated break duration exceeds 60 minutes.</p>
                </div>
                <Switch
                  checked={settings.inAppBreakAlerts}
                  onChange={(val) => updateSetting('inAppBreakAlerts', val)}
                />
              </div>

              <div className="py-3 flex items-center justify-between gap-4">
                <div>
                  <p className="text-[13px] font-semibold text-ink">Audio Chime on Punch</p>
                  <p className="text-[11px] text-muted">Play subtle confirmation chime upon check-in and check-out.</p>
                </div>
                <Switch
                  checked={settings.soundEffects}
                  onChange={(val) => updateSetting('soundEffects', val)}
                />
              </div>

              <div className="py-3 flex items-center justify-between gap-4">
                <div>
                  <p className="text-[13px] font-semibold text-ink">Browser Push Notifications</p>
                  <p className="text-[11px] text-muted">Allow system alerts when dashboard is minimized in background tab.</p>
                </div>
                <Switch
                  checked={settings.desktopNotifications}
                  onChange={(val) => {
                    updateSetting('desktopNotifications', val);
                    if (val && typeof window !== 'undefined' && 'Notification' in window) {
                      Notification.requestPermission();
                    }
                  }}
                />
              </div>
            </div>
          </Card>
        </div>
      )}

      {/* ========================================================================= */}
      {/* TAB 3: SECURITY & SESSIONS */}
      {/* ========================================================================= */}
      {activeTab === 'security' && <Security />}

      {/* ========================================================================= */}
      {/* TAB 4: GPS & PRIVACY */}
      {/* ========================================================================= */}
      {activeTab === 'privacy' && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
          {/* Location Telemetry Settings */}
          <Card
            title="GPS Telemetry & Geofence"
            subtext="Manage location capture and campus perimeter verification."
          >
            <div className="flex flex-col divide-y divide-line/30 pt-1">
              <div className="py-3 flex items-center justify-between gap-4">
                <div>
                  <p className="text-[13px] font-semibold text-ink">High Accuracy GPS Acquisition</p>
                  <p className="text-[11px] text-muted">
                    Uses device satellite & Wi-Fi triangulation for meter-precision attendance stamps.
                  </p>
                </div>
                <Switch
                  checked={settings.gpsHighAccuracy}
                  onChange={(val) => updateSetting('gpsHighAccuracy', val)}
                />
              </div>

              <div className="py-3 flex items-center justify-between gap-4">
                <div>
                  <p className="text-[13px] font-semibold text-ink">Campus Geofence Alerts</p>
                  <p className="text-[11px] text-muted">
                    Prompt check-in when entering Hyderabad Campus (Tower B, 300m radius).
                  </p>
                </div>
                <Switch
                  checked={settings.geofenceAlerts}
                  onChange={(val) => updateSetting('geofenceAlerts', val)}
                />
              </div>

              <div className="py-3 flex items-center justify-between gap-4">
                <div>
                  <p className="text-[13px] font-semibold text-ink">Record Location Telemetry</p>
                  <p className="text-[11px] text-muted">
                    Store latitude & longitude with punch timestamps for manager audit compliance.
                  </p>
                </div>
                <Switch
                  checked={settings.recordLocationTelemetry}
                  onChange={(val) => updateSetting('recordLocationTelemetry', val)}
                />
              </div>

              {/* Privacy Disclosure */}
              <div className="py-3">
                <div className="p-3.5 rounded-tpl bg-surface2/40 border border-line/60 flex items-start gap-3">
                  <MapPin className="w-4 h-4 text-accent shrink-0 mt-0.5" />
                  <div className="text-[11.5px] text-muted leading-relaxed">
                    <p className="text-ink font-semibold mb-1">Privacy Guarantee:</p>
                    GPS telemetry is captured <strong className="text-accent">only at the exact moment</strong> you tap
                    "Check In" or "Check Out". The HRMS never tracks background location or travels between punches.
                  </div>
                </div>
              </div>
            </div>
          </Card>

          {/* Data Portability / Export */}
          <Card
            title="Data Portability & Export"
            subtext="Download your complete personal HR employment record."
          >
            <div className="flex flex-col gap-4 pt-1">
              <p className="text-[12px] text-muted leading-relaxed">
                Under the Indian Digital Personal Data Protection (DPDP) Act 2023, you have full ownership and right to
                access your recorded HR data. This includes your attendance timestamps, leave accruals, salary history,
                and session logs.
              </p>

              <div className="p-4 rounded-tpl bg-surface2/40 border border-line flex items-center justify-between">
                <div>
                  <div className="flex items-center gap-2 mb-1">
                    <FileText className="w-4 h-4 text-accent" />
                    <span className="font-semibold text-[13px] text-ink">Comprehensive HR Data Package</span>
                  </div>
                  <p className="text-[11px] text-muted">Formatted JSON audit export · Updated as of today</p>
                </div>
                <SecondaryButton onClick={handleExportData} className="text-[12px] py-1.5 px-3">
                  <Download className="w-3.5 h-3.5 mr-1.5 text-accent" />
                  Export JSON
                </SecondaryButton>
              </div>

              <div className="p-3.5 rounded-tpl bg-surface2/30 border border-line/50 text-[11px] text-muted">
                <span className="font-bold text-ink block mb-0.5">Statutory Retention Policy</span>
                Statutory salary slips, tax TDS statements, and PF contribution logs are preserved for a mandatory 7-year
                period as required by Indian Labor regulations.
              </div>
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}

export default Settings;

