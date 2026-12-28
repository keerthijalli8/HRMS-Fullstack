import React, { useCallback, useState } from 'react';
import Card from '../components/Card';
import Tabs from '../components/Tabs';
import Calendar from '../components/Calendar';
import Tag from '../components/Tag';
import Avatar from '../components/Avatar';
import { apiClient } from '../../../api/index.js';
import {
  hasBackendSession,
  notifyLeaveUpdated,
} from '../../employee/services/leaveService.js';
import { mapManagerQueueLeave } from '../utils/leaveAdapter.js';
import { useAuth } from '../../../auth/AuthContext.jsx';
import { useLiveRefresh } from '../../../hooks/useLiveData.js';
import MyLeave from '../../../shared/MyLeave.jsx';
import {
  Check,
  X,
  AlertTriangle,
  User,
  Users,
} from 'lucide-react';

export default function LeaveRequests({
  pendingLeaves = [],
  approvedLeaves = [],
  rejectedLeaves = [],
  onApproveLeave,
  onRejectLeave,
  calendarDays,
  onSelectEmployee,
  employees = [],
  onTriggerToast,
}) {
  // Primary view: 'team' (Approvals queue) or 'manager' (Manager's own leave & Admin approval)
  const [activeView, setActiveView] = useState('team');

  // Team Queue State
  const [queueTab, setQueueTab] = useState('pending');
  const [roleFilter, setRoleFilter] = useState('all');
  const [confirmDecision, setConfirmDecision] = useState(null); // { action: 'approve' | 'reject', req }
  const [rejectionReason, setRejectionReason] = useState('');
  const [queueLoading, setQueueLoading] = useState(false);
  const [queueError, setQueueError] = useState('');
  const [processingId, setProcessingId] = useState(null);
  const [teamPending, setTeamPending] = useState([]);
  const [teamApproved, setTeamApproved] = useState([]);
  const [teamRejected, setTeamRejected] = useState([]);
  const [teamCounts, setTeamCounts] = useState(null);

  const { user } = useAuth();
  const backend = hasBackendSession();
  const notify = (msg, undoFn) => {
    if (onTriggerToast) onTriggerToast(msg, undoFn);
  };

  const getMemberRole = (reqOrName) => {
    const targetId = typeof reqOrName === 'object' ? reqOrName?.employeeId : null;
    const targetName = typeof reqOrName === 'object' ? reqOrName?.name : reqOrName;
    const emp = employees.find(
      (e) => (targetId && e.id === targetId) || (targetName && e.name === targetName)
    );
    return emp?.orgRole || 'Employee';
  };

  const roleFilterTabs = [
    { id: 'all', label: 'All Roles' },
    { id: 'HR', label: 'HRs' },
    { id: 'Team Lead', label: 'Team Leads' },
    { id: 'Employee', label: 'Employees' },
  ];

  const filterByRole = (list) =>
    roleFilter === 'all' ? list : list.filter((req) => getMemberRole(req) === roleFilter);

  const mapBackendTeamLeave = useCallback((item) => mapManagerQueueLeave(item), []);

  const loadManagerQueue = useCallback(async () => {
    if (!backend) return;
    setQueueLoading(true);
    setQueueError('');
    try {
      const [pendingRes, historyRes] = await Promise.all([
        apiClient.get('/v1/leaves/manager/pending'),
        apiClient.get('/v1/leaves/manager/history'),
      ]);
      const pendingRows = Array.isArray(pendingRes?.data) ? pendingRes.data : [];
      const historyRows = Array.isArray(historyRes?.data) ? historyRes.data : [];
      setTeamPending(pendingRows.map(mapBackendTeamLeave));
      setTeamApproved(
        historyRows
          .filter((item) => String(item.status || '').toLowerCase() === 'approved')
          .map(mapBackendTeamLeave)
      );
      setTeamRejected(
        historyRows
          .filter((item) => String(item.status || '').toLowerCase() === 'rejected')
          .map(mapBackendTeamLeave)
      );
      if (pendingRes?.counts || historyRes?.counts) {
        setTeamCounts(pendingRes?.counts || historyRes?.counts);
      }
    } catch (error) {
      setQueueError(error?.message || 'Unable to load manager leave queue.');
    } finally {
      setQueueLoading(false);
    }
  }, [backend, mapBackendTeamLeave]);

  useLiveRefresh(loadManagerQueue, ['leaves', 'employees']);

  const effectivePending = backend ? teamPending : pendingLeaves;
  const effectiveApproved = backend ? teamApproved : approvedLeaves;
  const today = new Date();
  const thisMonth = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}`;
  const leaveThisMonth = effectiveApproved.filter((item) =>
    item.startDate && item.startDate.slice(0, 7) <= thisMonth && (item.endDate || item.startDate).slice(0, 7) >= thisMonth);
  const effectiveRejected = backend ? teamRejected : rejectedLeaves;

  const visiblePending = filterByRole(effectivePending);
  const visibleApproved = filterByRole(effectiveApproved);
  const visibleRejected = filterByRole(effectiveRejected);

  const queueTabs = [
    { id: 'pending', label: 'Pending', count: roleFilter === 'all' && teamCounts ? teamCounts.pending : visiblePending.length },
    { id: 'approved', label: 'Approved', count: roleFilter === 'all' && teamCounts ? teamCounts.approved : visibleApproved.length },
    { id: 'rejected', label: 'Rejected', count: roleFilter === 'all' && teamCounts ? teamCounts.rejected : visibleRejected.length },
  ];

  const handleOpenConfirm = (action, req) => {
    setQueueError('');
    setRejectionReason('');
    setConfirmDecision({ action, req });
  };

  const handleConfirmDecision = async () => {
    if (!confirmDecision) return;
    const { action, req } = confirmDecision;
    setProcessingId(req.id);
    setQueueError('');

    if (backend) {
      try {
        if (action === 'approve') {
          await apiClient.post(`/v1/leaves/${encodeURIComponent(req.id)}/approve`, {
            comment: 'Approved by Manager',
          });
          notifyLeaveUpdated({ id: req.id, status: 'Approved' });
          notify(`Approved ${req.type || 'leave'} for ${req.name}.`);
        } else {
          await apiClient.post(`/v1/leaves/${encodeURIComponent(req.id)}/reject`, {
            reason: rejectionReason.trim() || 'Rejected by Manager',
          });
          notifyLeaveUpdated({ id: req.id, status: 'Rejected' });
          notify(`Rejected ${req.type || 'leave'} for ${req.name}.`);
        }
        setConfirmDecision(null);
        setRejectionReason('');
        await loadManagerQueue();
      } catch (error) {
        const msg = error?.message || `Unable to ${action} leave request.`;
        setQueueError(msg);
        notify(msg);
      } finally {
        setProcessingId(null);
      }
      return;
    }

    if (action === 'approve') {
      onApproveLeave?.(req);
    } else {
      onRejectLeave?.({ ...req, customReason: rejectionReason.trim() || 'Operational constraints' });
    }
    setConfirmDecision(null);
    setRejectionReason('');
    setProcessingId(null);
  };

  return (
    <div className="flex flex-col gap-[var(--gap)] w-full">
      {/* ============================================================== */}
      {/* TOP NAVIGATION & SWITCHER STRIP                               */}
      {/* ============================================================== */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-1 border-b border-line/40">
        <div className="flex items-center gap-1.5 p-1 bg-surface2/70 border border-line rounded-xl">
          <button
            type="button"
            onClick={() => setActiveView('team')}
            className={`flex items-center gap-2 px-3.5 py-1.5 rounded-lg text-[12.5px] font-bold transition-all cursor-pointer ${
              activeView === 'team'
                ? 'bg-accent text-on-accent shadow-sm'
                : 'text-muted hover:text-ink hover:bg-surface2'
            }`}
          >
            <Users size={14} />
            <span>Team Approvals</span>
            <span
              className={`px-1.5 py-0.2 rounded-full text-[10px] font-mono font-bold ${
                activeView === 'team'
                  ? 'bg-accent/25 text-ink'
                  : 'bg-warn/15 text-warn border border-warn/30'
              }`}
            >
              {visiblePending.length}
            </span>
          </button>

          <button
            type="button"
            onClick={() => setActiveView('manager')}
            className={`flex items-center gap-2 px-3.5 py-1.5 rounded-lg text-[12.5px] font-bold transition-all cursor-pointer ${
              activeView === 'manager'
                ? 'bg-accent text-on-accent shadow-sm'
                : 'text-muted hover:text-ink hover:bg-surface2'
            }`}
          >
            <User size={14} />
            <span>My Leave</span>
          </button>
        </div>

      </div>

      {/* ============================================================== */}
      {/* VIEW A: TEAM LEAVE APPROVALS QUEUE (MANAGER APPROVES EMPLOYEES) */}
      {/* ============================================================== */}
      {activeView === 'team' && (
        <div className="flex flex-col gap-[var(--gap)] w-full">
          <Card
            dataW="leaveq"
            title="Leave requests queue"
            headerAction={
              <Tabs
                tabs={queueTabs}
                activeId={queueTab}
                onChange={setQueueTab}
                size="sm"
              />
            }
          >
            {queueError && (
              <div role="alert" className="rounded-xl border border-bad/40 bg-bad/10 px-3 py-2 text-[12.5px] text-bad font-medium">
                {queueError}
              </div>
            )}
            {queueLoading && (
              <div className="py-3 text-[12.5px] text-muted">
                Loading leave requests...
              </div>
            )}
            {/* Role Tier Filter Tabs */}
            <div className="pb-2 border-b border-line/40">
              <Tabs
                tabs={roleFilterTabs}
                activeId={roleFilter}
                onChange={setRoleFilter}
                size="sm"
              />
            </div>

            <div className="flex flex-col divide-y divide-dashed divide-line">
              {/* PENDING LIST */}
              {queueTab === 'pending' &&
                visiblePending.map((req) => {
                  const orgRole = getMemberRole(req);
                  return (
                    <div
                      key={req.id}
                      className="py-3 flex flex-col gap-2.5 group hover:bg-surface2/30 px-2 rounded-lg transition-colors"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-2.5 min-w-0">
                          <Avatar name={req.name} size={32} customBg={req.avatarBg} />
                          <div className="flex flex-col min-w-0">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <span className="font-bold text-[14px] text-ink hover:text-accent transition-colors">
                                {req.name}
                              </span>
                              <span
                                className={`px-1.5 py-0.5 rounded-full text-[9.5px] font-mono font-bold border ${
                                  orgRole === 'HR'
                                    ? 'bg-accent2/15 text-accent2 border-accent2/40'
                                    : orgRole === 'Team Lead'
                                    ? 'bg-accent/15 text-accent border-accent/40'
                                    : 'bg-surface2 text-muted border-line'
                                }`}
                              >
                                {orgRole}
                              </span>
                            </div>
                            <span className="text-[11px] text-muted truncate">
                              {req.role}{req.department ? ` · ${req.department}` : ''}
                            </span>
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0 flex-wrap justify-end">
                          <Tag>{req.type || 'Leave'}</Tag>
                          <span className="px-2 py-0.5 rounded-full text-[10.5px] font-semibold bg-warn/15 text-warn border border-warn/30">
                            {req.status || 'Pending'}
                          </span>
                        </div>
                      </div>

                      {/* Leave details & overlap warning */}
                      <div className="flex flex-col gap-1 text-[12px] bg-surface2/40 p-2.5 rounded-lg border border-line/40">
                        <div className="flex items-center justify-between flex-wrap gap-2">
                          <span className="text-ink font-semibold">{req.dates}</span>
                          <strong className="text-ink font-bold font-mono">{req.days}</strong>
                        </div>

                        {req.subDetails && (
                          <span className="text-muted text-[11.5px]">{req.subDetails}</span>
                        )}

                        {req.overlapWarning && (
                          <div className="flex items-center gap-1.5 text-warn font-semibold text-[11px] mt-1 pt-1 border-t border-warn/20">
                            <AlertTriangle size={13} />
                            <span>Team overlap: 2+ engineers requested off on 12 Nov</span>
                          </div>
                        )}

                        <div className="text-muted/90 italic text-[11.5px] mt-0.5">
                          "{req.reason}"
                        </div>
                      </div>

                      <div className="flex items-center justify-end gap-2 pt-0.5 flex-wrap">
                        <button
                          type="button"
                          disabled={processingId === req.id}
                          onClick={() => handleOpenConfirm('approve', req)}
                          aria-label={`Approve leave for ${req.name}`}
                          className="py-1.5 px-3 rounded-xl text-[12px] font-bold flex items-center gap-1.5 hover:brightness-110 active:scale-95 transition-all shadow-sm cursor-pointer disabled:opacity-50"
                          style={{
                            backgroundColor: 'var(--accent)',
                            color: 'var(--on-accent)',
                          }}
                        >
                          <Check size={14} strokeWidth={2.5} />
                          <span>{processingId === req.id ? 'Processing...' : 'Approve Leave'}</span>
                        </button>

                        <button
                          type="button"
                          disabled={processingId === req.id}
                          onClick={() => handleOpenConfirm('reject', req)}
                          aria-label={`Reject leave for ${req.name}`}
                          className="py-1.5 px-3 rounded-xl text-[12px] font-semibold bg-surface2 border border-line hover:border-bad/60 hover:text-bad text-muted flex items-center gap-1.5 transition-all active:scale-95 cursor-pointer disabled:opacity-50"
                        >
                          <X size={14} />
                          <span>Reject</span>
                        </button>
                      </div>
                    </div>
                  );
                })}

              {/* APPROVED LIST */}
              {queueTab === 'approved' &&
                visibleApproved.map((req) => {
                  const orgRole = getMemberRole(req);
                  return (
                    <div key={req.id} className="py-3 flex items-center justify-between gap-2 px-2">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <Avatar name={req.name} size={30} />
                        <div className="flex flex-col min-w-0">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span className="text-[13px] font-bold text-ink">{req.name}</span>
                            <Tag>{orgRole}</Tag>
                            {req.type && <Tag>{req.type}</Tag>}
                          </div>
                          <span className="text-[11.5px] text-muted">
                            {req.dates}{req.days ? ` · ${req.days}` : ''}
                          </span>
                          {req.reason && (
                            <span className="text-[11px] text-muted italic truncate">
                              "{req.reason}"
                            </span>
                          )}
                        </div>
                      </div>
                      <span className="text-[11px] text-accent font-semibold flex items-center gap-1 shrink-0">
                        <Check size={13} />
                        Approved
                      </span>
                    </div>
                  );
                })}

              {/* REJECTED LIST */}
              {queueTab === 'rejected' &&
                visibleRejected.map((req) => {
                  const orgRole = getMemberRole(req);
                  return (
                    <div key={req.id} className="py-3 flex items-center justify-between gap-2 px-2">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <Avatar name={req.name} size={30} />
                        <div className="flex flex-col min-w-0">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span className="text-[13px] font-bold text-ink">{req.name}</span>
                            <Tag>{orgRole}</Tag>
                            {req.type && <Tag>{req.type}</Tag>}
                          </div>
                          <span className="text-[11.5px] text-muted">
                            {req.dates}{req.days ? ` · ${req.days}` : ''} · Reason: {req.reason}
                          </span>
                        </div>
                      </div>
                      <span className="text-[11px] text-bad font-semibold flex items-center gap-1 shrink-0">
                        <X size={13} />
                        Rejected
                      </span>
                    </div>
                  );
                })}

              {/* Empty states */}
              {queueTab === 'pending' && visiblePending.length === 0 && (
                <div className="py-10 text-center text-muted italic text-[13px]">
                  No pending leave requests matching the selected role filter.
                </div>
              )}
              {queueTab === 'approved' && visibleApproved.length === 0 && (
                <div className="py-10 text-center text-muted italic text-[13px]">
                  No approved leave requests matching the selected role filter.
                </div>
              )}
              {queueTab === 'rejected' && visibleRejected.length === 0 && (
                <div className="py-10 text-center text-muted italic text-[13px]">
                  No rejected leave requests matching the selected role filter.
                </div>
              )}
            </div>
          </Card>
        </div>
      )}

      {/* ============================================================== */}
      {/* VIEW B: THE MANAGER'S OWN LEAVE                                */}
      {/* ============================================================== */}
      {activeView === 'manager' && <MyLeave currentUserId={user?.employeeId} />}

      {/* ============================================================== */}
      {/* 2. TEAM MASTER CALENDAR (EVENTS, LEAVES & SCHEDULES)           */}
      {/* ============================================================== */}
      <div className="w-full">
        <Card
          dataW="leavecal"
          title="Team Calendar: Department Events, Leaves & Schedules"
        >
          <Calendar days={calendarDays} />

          {/* All leave this month summary */}
          <div className="flex flex-col gap-2 pt-3 border-t border-line/40">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">
                Active approved leaves this month
              </span>
              <span className="text-[11px] text-accent font-mono font-semibold">
                {today.toLocaleDateString('en-US', { month: 'long', year: 'numeric' })}
              </span>
            </div>

            {leaveThisMonth.length === 0 ? (
              <p className="py-4 text-center text-muted text-[12.5px]">No approved leave this month.</p>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-4 gap-2">
                {leaveThisMonth.map((item) => (
                  <div key={item.id} className="p-2.5 rounded-lg bg-surface2/60 border border-line/50">
                    <span className="text-[12.5px] font-bold text-ink block">{item.name}</span>
                    <span className="text-[10.5px] text-muted font-mono block">{item.type}</span>
                    <span className="text-[11px] text-accent2">{item.dates}{item.days ? ` (${item.days})` : ''}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </Card>
      </div>

      {/* Confirmation Dialog for Approve / Reject Leave */}
      {confirmDecision && (
        <div className="fixed inset-0 z-[100] bg-black/50 flex items-center justify-center p-4">
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="mgr-leave-confirm-title"
            className="w-full max-w-md rounded-2xl bg-surface border border-line shadow-2xl p-5 flex flex-col gap-4"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 id="mgr-leave-confirm-title" className="text-[15px] font-display font-bold text-ink">
                  {confirmDecision.action === 'approve' ? 'Approve Leave Request?' : 'Reject Leave Request?'}
                </h3>
                <p className="text-[12px] text-muted mt-1">
                  {confirmDecision.req.name} · {confirmDecision.req.type} ({confirmDecision.req.days})
                </p>
              </div>
              <button
                type="button"
                onClick={() => setConfirmDecision(null)}
                aria-label="Close confirmation dialog"
                className="p-1.5 rounded-lg text-muted hover:text-ink hover:bg-surface2 cursor-pointer"
              >
                <X size={16} />
              </button>
            </div>

            <div className="rounded-xl bg-surface2/60 border border-line/60 p-3 text-[12px] flex flex-col gap-1">
              <div className="flex justify-between gap-2">
                <span className="text-muted">Dates</span>
                <span className="font-semibold text-ink">{confirmDecision.req.dates}</span>
              </div>
              {confirmDecision.req.department && (
                <div className="flex justify-between gap-2">
                  <span className="text-muted">Department</span>
                  <span className="text-ink">{confirmDecision.req.department}</span>
                </div>
              )}
              <div className="flex justify-between gap-2">
                <span className="text-muted">Reason</span>
                <span className="text-ink text-right">{confirmDecision.req.reason}</span>
              </div>
            </div>

            {confirmDecision.action === 'reject' && (
              <div className="flex flex-col gap-1.5">
                <label htmlFor="mgr-reject-reason" className="text-[12px] font-semibold text-ink">
                  Rejection reason
                </label>
                <input
                  id="mgr-reject-reason"
                  type="text"
                  value={rejectionReason}
                  onChange={(e) => setRejectionReason(e.target.value)}
                  placeholder="e.g., Sprint release window coverage needed"
                  className="w-full bg-surface2 border border-line rounded-xl px-3 py-2 text-[12.5px] text-ink focus:outline-none focus:border-bad"
                />
              </div>
            )}

            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={Boolean(processingId)}
                onClick={() => setConfirmDecision(null)}
                className="px-3.5 py-2 rounded-xl border border-line bg-surface2 text-[12.5px] font-semibold text-muted hover:text-ink cursor-pointer disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={Boolean(processingId)}
                onClick={handleConfirmDecision}
                className={`px-4 py-2 rounded-xl text-[12.5px] font-bold cursor-pointer disabled:opacity-50 ${
                  confirmDecision.action === 'approve'
                    ? 'bg-accent text-on-accent'
                    : 'bg-bad text-white'
                }`}
              >
                {processingId
                  ? 'Processing...'
                  : confirmDecision.action === 'approve'
                  ? 'Confirm Approval'
                  : 'Confirm Rejection'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
