import React, { useEffect, useState } from 'react';
import { AppearanceSettings } from '../../../../components/AppearanceSettings.jsx';
import MyProfile from '../../../../shared/MyProfile.jsx';
import Security from '../../../../shared/Security.jsx';
import { Button, Panel } from '../../../../shared/ui.jsx';
import { useTeamLead } from '../../context/TeamLeadContext.jsx';

// The header reads the same key to decide which notifications to show.
const SETTINGS_STORAGE_PREFIX = 'technomold_user_settings_v1';

const NOTIFICATION_OPTIONS = [
  ['inAppEnabled', 'All notifications', 'Show notifications in the portal and on the bell.'],
  ['inAppAnnouncements', 'Announcements', 'Company and department news.'],
  ['inAppLeave', 'Leave and approvals', 'Leave requests and decisions.'],
  ['inAppTasks', 'Tasks', 'New tasks and status changes.'],
  ['inAppAttendance', 'Attendance', 'Attendance and correction requests.'],
  ['inAppProjects', 'Projects', 'Project status, deadlines and milestones.'],
  ['inAppPerformance', 'Performance', 'Reviews, feedback and goals.'],
  ['inAppWork', 'Other work updates', 'Everything else about your work.'],
];

const SECTIONS = [
  ['profile', 'My profile'],
  ['notifications', 'Notifications'],
  ['appearance', 'Appearance'],
  ['security', 'Password and security'],
];

const settingsKey = (userId) => `${SETTINGS_STORAGE_PREFIX}:${encodeURIComponent(String(userId).trim().toLowerCase())}`;

function readSettings(userId) {
  try {
    const value = JSON.parse(localStorage.getItem(settingsKey(userId)) || '{}');
    return value && typeof value === 'object' ? value : {};
  } catch {
    return {};
  }
}

function NotificationSettings({ userId }) {
  const [stored, setStored] = useState(() => readSettings(userId).notifications || {});
  const isOn = (key) => stored[key] !== false;

  useEffect(() => {
    const refresh = () => setStored(readSettings(userId).notifications || {});
    window.addEventListener('storage', refresh);
    return () => window.removeEventListener('storage', refresh);
  }, [userId]);

  const save = (notifications) => {
    localStorage.setItem(settingsKey(userId), JSON.stringify({ ...readSettings(userId), notifications }));
    window.dispatchEvent(new CustomEvent('technomold:user-settings-updated', { detail: { key: settingsKey(userId) } }));
    setStored(notifications);
  };

  return (
    <Panel title="Notifications" note="Choose what the bell shows. Hidden notifications are not deleted." actions={<Button onClick={() => save({})}>Turn all on</Button>}>
      <div className="sh-lines">
        {NOTIFICATION_OPTIONS.map(([key, label, note]) => (
          <div key={key}>
            <span>{label}<span className="sh-sub">{note}</span></span>
            <input
              type="checkbox"
              aria-label={label}
              checked={isOn(key)}
              disabled={key !== 'inAppEnabled' && !isOn('inAppEnabled')}
              onChange={(e) => save({ ...stored, [key]: e.target.checked })}
            />
          </div>
        ))}
      </div>
    </Panel>
  );
}

function Appearance({ density, setDensity, onSaved }) {
  return (
    <Panel title="Appearance">
      <div className="sh-row" style={{ marginBottom: 14 }}>
        <Button active={density === 'comfortable'} onClick={() => setDensity('comfortable')}>Comfortable spacing</Button>
        <Button active={density === 'compact'} onClick={() => setDensity('compact')}>Compact spacing</Button>
      </div>
      <AppearanceSettings onSaved={(_saved, message) => onSaved(message)} />
    </Panel>
  );
}

export const Settings = () => {
  const { currentUser, density, setDensity, triggerToast } = useTeamLead();
  const [section, setSection] = useState('profile');
  const userId = currentUser?.employeeId || currentUser?.id || '';

  return (
    <div className="sh-stack">
      <nav className="sh-row" aria-label="Settings">
        {SECTIONS.map(([id, label]) => <Button key={id} active={section === id} onClick={() => setSection(id)}>{label}</Button>)}
      </nav>
      {section === 'profile' && <MyProfile />}
      {section === 'notifications' && <NotificationSettings key={userId} userId={userId} />}
      {section === 'appearance' && <Appearance density={density} setDensity={setDensity} onSaved={(message) => triggerToast?.(message)} />}
      {section === 'security' && <Security />}
    </div>
  );
};
