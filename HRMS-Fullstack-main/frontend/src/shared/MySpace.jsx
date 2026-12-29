import React from 'react';
import { useSearchParams } from 'react-router-dom';
import { AppearanceSettings } from '../components/AppearanceSettings.jsx';
import { useAuth } from '../auth/AuthContext.jsx';
import Meetings from './Meetings.jsx';
import MyAssets from './MyAssets.jsx';
import MyAttendance from './MyAttendance.jsx';
import MyDocuments from './MyDocuments.jsx';
import MyLeave from './MyLeave.jsx';
import MyPayslips from './MyPayslips.jsx';
import MyProfile from './MyProfile.jsx';
import MyTimesheet from './MyTimesheet.jsx';
import Security from './Security.jsx';
import SupportTickets from './SupportTickets.jsx';
import { Button } from './ui.jsx';

const TABS = [
  ['profile', 'Profile', () => <MyProfile />],
  ['leave', 'Leave', (id) => <MyLeave currentUserId={id} />],
  ['attendance', 'Attendance', (id) => <MyAttendance currentUserId={id} />],
  ['timesheet', 'Timesheet', (id) => <MyTimesheet currentUserId={id} />],
  ['payslips', 'Payslips', () => <MyPayslips />],
  ['meetings', 'Meetings', (id, { canSchedule }) => <Meetings canSchedule={canSchedule} />],
  ['documents', 'Documents', (id) => <MyDocuments currentUserId={id} />],
  ['equipment', 'Equipment', () => <MyAssets />],
  ['tickets', 'Help tickets', () => <SupportTickets />],
  ['security', 'Password and sessions', () => <Security />],
  ['appearance', 'Appearance', () => <AppearanceSettings />],
];

/**
 * Everything a person needs for themselves, in one page. HR, Admin and IT Admin
 * use it so their own leave, payslips and tickets work like any other employee's.
 */
export default function MySpace({ hide = [], canSchedule = true }) {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const tabs = TABS.filter(([id]) => !hide.includes(id));
  const active = tabs.find(([id]) => id === params.get('view')) || tabs[0];

  return (
    <div className="sh-stack">
      <nav className="sh-row" aria-label="My space">
        {tabs.map(([id, label]) => (
          <Button key={id} active={id === active[0]} aria-current={id === active[0] ? 'page' : undefined} onClick={() => setParams({ view: id })}>{label}</Button>
        ))}
      </nav>
      {active[2](user?.employeeId, { canSchedule })}
    </div>
  );
}
