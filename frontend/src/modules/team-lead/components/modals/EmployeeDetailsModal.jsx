import React, { useState } from 'react';
import { Award, Clock, User, X } from 'lucide-react';
import { Avatar } from '../common/Avatar.jsx';
import { StatusBadge } from '../common/StatusBadge.jsx';
import { formatDate } from '../../utils/helpers.js';
import { ModalPortal } from '../common/ModalPortal.jsx';

const TABS = [
  { id: 'profile', label: 'Profile & Info', icon: User },
  { id: 'attendance', label: 'Attendance & Leaves', icon: Clock },
  { id: 'performance', label: 'Performance & Skills', icon: Award },
];

const shown = (value) => (value === null || value === undefined || value === '' ? '—' : value);
const LABEL = 'mb-2 text-[11px] font-semibold text-slate-200';

const Fact = ({ label, value, note }) => (
  <div className="min-w-0 rounded-xl border border-line/40 bg-surface2/50 p-2.5">
    <span className="block text-[10.5px] font-semibold text-slate-200">{label}</span>
    <span className="block truncate text-ink" title={String(shown(value))}>{shown(value)}</span>
    {note && <span className="block text-[10.5px] text-slate-200">{note}</span>}
  </div>
);

/** A read-only look at one team member. HR changes these details; the person changes their own profile. */
export const EmployeeDetailsModal = ({ employee, isOpen, onClose }) => {
  const [activeTab, setActiveTab] = useState('profile');
  if (!isOpen || !employee) return null;

  const attendance = employee.attendanceSummary || {};
  const leave = (bucket) => {
    const balance = employee.leaveBalance?.[bucket];
    return balance ? `${balance.remaining} of ${balance.total} left` : null;
  };
  const department = employee.department || employee.dept;

  return (
    <ModalPortal onClose={onClose} ariaLabelledby="employee-modal-title">
      <div className="relative max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-2xl border !border-[#34515b] !bg-[#142c37] p-4 text-white shadow-2xl">
        <button
          type="button"
          onClick={onClose}
          className="absolute right-3 top-3 rounded-full p-1.5 text-muted transition hover:bg-surface2 hover:text-ink"
          aria-label="Close"
        >
          <X className="h-4 w-4" />
        </button>

        <div className="flex items-start gap-3 border-b border-line/60 pb-3 pr-10">
          <Avatar name={employee.name} size="lg" />
          <div className="min-w-0 flex-1 space-y-1">
            <h2 id="employee-modal-title" className="truncate font-display text-lg font-bold text-white sm:text-xl">
              {employee.name}
            </h2>
            {employee.statusToday && <StatusBadge status={employee.statusToday} />}
            <div className="truncate text-xs text-slate-200">
              {[employee.designation, department, `ID: ${employee.id}`].filter(Boolean).join(' · ')}
            </div>
            <div className="text-[11px] text-slate-200">
              Joined: {employee.joined ? formatDate(employee.joined) : '—'}
            </div>
          </div>
        </div>

        <div className="mt-3 flex gap-1 overflow-x-auto border-b border-line/60 pb-1 text-xs">
          {TABS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setActiveTab(id)}
              className={`flex items-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-2 font-semibold transition ${
                activeTab === id ? 'border border-line bg-surface2 text-accent' : 'text-muted hover:text-ink'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>

        {activeTab === 'profile' && (
          <div className="space-y-4 py-3 text-xs">
            <div>
              <h4 className={LABEL}>Work details</h4>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                <Fact label="Designation" value={employee.designation} />
                <Fact label="Department" value={department} />
                <Fact label="Employment type" value={employee.type} />
                <Fact label="Reporting manager" value={employee.reportingManager} />
                <Fact label="Work location" value={employee.workLocation} />
              </div>
            </div>
            <div>
              <h4 className={LABEL}>Contact</h4>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <Fact label="Work email" value={employee.email} />
                <Fact label="Mobile phone" value={employee.phone} />
                <Fact label="Emergency contact" value={employee.emergencyContact} />
                <Fact label="Blood group" value={employee.bloodGroup} />
              </div>
            </div>
            <p className="text-[11px] text-slate-200">Salary and tax documents are visible only to HR and the employee.</p>
          </div>
        )}

        {activeTab === 'attendance' && (
          <div className="space-y-4 py-3 text-xs">
            <div>
              <h4 className={LABEL}>
                Attendance in {new Date().toLocaleDateString('en-GB', { month: 'long', year: 'numeric' })}
              </h4>
              <div className="grid grid-cols-3 gap-2">
                <Fact label="Present days" value={attendance.presentDays} />
                <Fact label="Late days" value={attendance.lateDays} />
                <Fact label="Work from home days" value={attendance.wfhDays} />
              </div>
            </div>
            <div>
              <h4 className={LABEL}>Leave balance this year</h4>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <Fact label="Casual leave" value={leave('casual')} />
                <Fact label="Sick leave" value={leave('sick')} />
                <Fact label="Earned leave" value={leave('earned')} />
                <Fact label="Unpaid days taken" value={employee.leaveBalance?.unpaid} />
              </div>
            </div>
          </div>
        )}

        {activeTab === 'performance' && (
          <div className="space-y-4 py-3 text-xs">
            <div className="grid grid-cols-2 gap-2">
              <Fact label="Performance score" value={employee.performanceScore} note="Out of 100, from completed reviews" />
              <Fact label="Open tasks" value={employee.assignedTasksCount} />
            </div>
            <div>
              <h4 className={LABEL}>Skills</h4>
              {employee.skills?.length ? (
                <div className="flex flex-wrap gap-1.5">
                  {employee.skills.map((skill) => (
                    <span key={skill} className="rounded-lg border border-line bg-surface2 px-2.5 py-1 text-xs font-medium text-ink">
                      {skill}
                    </span>
                  ))}
                </div>
              ) : (
                <p className="text-slate-200">No skills on this person&apos;s profile yet.</p>
              )}
            </div>
          </div>
        )}
      </div>
    </ModalPortal>
  );
};
