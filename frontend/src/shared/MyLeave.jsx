import React, { useState } from 'react';
import { apiClient } from '../api/index.js';
import { useLiveData } from '../hooks/useLiveData.js';
import { Button, DataTable, Field, Message, Panel, Tag } from './ui.jsx';
import { appConfirm, appPrompt } from '../components/AppDialog.jsx';

// The same names and balance keys the server uses.
const LEAVE_TYPES = [
  ['casual', 'Casual Leave'],
  ['sick', 'Sick Leave'],
  ['earned', 'Earned Leave'],
  ['compoff', 'Comp-off'],
  ['maternity', 'Maternity Leave'],
  ['paternity', 'Paternity Leave'],
  ['unpaid', 'Unpaid Leave (LOP)'],
];
const EMPTY = { leaveType: 'Casual Leave', startDate: '', endDate: '', halfDay: false, reason: '' };

const loadLeave = async (employeeId) => {
  const [requests, balances, holidays] = await Promise.all([
    apiClient.get('/v1/leaves'),
    apiClient.get('/v1/leaves/balances'),
    apiClient.get('/v1/holidays'),
  ]);
  return {
    requests: (requests.data || []).filter((r) => r.employeeId === employeeId),
    balances: balances.data || {},
    holidays: new Set((holidays.data || []).map((h) => String(h.date || h.holidayDate).slice(0, 10))),
  };
};

function workingDays(from, to, holidays) {
  if (!from || !to || to < from) return 0;
  let count = 0;
  const day = new Date(`${from}T12:00:00Z`);
  const end = new Date(`${to}T12:00:00Z`);
  for (; day <= end; day.setUTCDate(day.getUTCDate() + 1)) {
    const weekend = [0, 6].includes(day.getUTCDay());
    if (!weekend && !holidays.has(day.toISOString().slice(0, 10))) count += 1;
  }
  return count;
}

/** The signed-in person's own leave: balances, new requests and withdrawing a pending request. */
export default function MyLeave({ currentUserId }) {
  const { data, loading, error, reload } = useLiveData(
    () => loadLeave(currentUserId),
    ['leaves', 'holidays'],
    { requests: [], balances: {}, holidays: new Set() }
  );
  const [form, setForm] = useState(null);
  const [dateChangeTarget, setDateChangeTarget] = useState(null);
  const [message, setMessage] = useState({});
  const [saving, setSaving] = useState(false);
  const todayIso = new Date().toISOString().slice(0, 10);
  const set = (key) => (e) => setForm((prev) => ({ ...prev, [key]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }));

  const fullDays = form ? workingDays(form.startDate, form.endDate, data.holidays) : 0;
  const days = form?.halfDay && fullDays === 1 ? 0.5 : fullDays;

  const run = async (request, success) => {
    setSaving(true);
    setMessage({});
    try {
      await request();
      setMessage({ success });
      await reload();
      return true;
    } catch (err) {
      setMessage({ error: err.message || 'This could not be saved.' });
      return false;
    } finally {
      setSaving(false);
    }
  };

  const apply = async (event) => {
    event.preventDefault();
    if (!days) {
      setMessage({ error: 'Choose dates that include at least one working day.' });
      return;
    }
    const { leaveType, startDate, endDate, reason } = form;
    const sent = await run(() => apiClient.post('/v1/leaves', { leaveType, startDate, endDate, reason, days }), 'Your leave request was sent for approval.');
    if (sent) setForm(null);
  };
  const withdraw = async (row) => {
    if (!(await appConfirm(`Withdraw your ${row.leaveType} request?`, { title: "Withdraw Leave Request", confirmLabel: "Withdraw", destructive: true }))) return;
    run(() => apiClient.post(`/v1/leaves/${encodeURIComponent(row.id)}/withdraw`), 'Your request was withdrawn.');
  };
  const cancelApproved = async (row) => {
    if (!(await appConfirm(
      `Cancel your approved ${row.leaveType} leave (${row.startDate} to ${row.endDate})? Your leave balance will be restored.`,
      { title: "Cancel Approved Leave", confirmLabel: "Cancel Leave", destructive: true }
    ))) return;
    const reason = await appPrompt('Optional reason for cancelling this approved leave:', '', {
      title: 'Cancellation Reason',
      inputLabel: 'Reason (optional)',
      confirmLabel: 'Confirm Cancellation',
      required: false,
    });
    if (reason === null) return;
    run(
      () => apiClient.post(`/v1/leaves/${encodeURIComponent(row.id)}/cancel-request`, { reason }),
      'Your approved leave was cancelled and your balance has been updated.'
    );
  };
  const openDateChange = (row) => {
    setForm(null);
    setMessage({});
    setDateChangeTarget({
      id: row.id,
      leaveType: row.leaveType,
      currentStart: row.startDate,
      currentEnd: row.endDate,
      currentDays: row.days,
      startDate: row.startDate,
      endDate: row.endDate,
      halfDay: Number(row.days) === 0.5,
      reason: '',
    });
  };
  const submitDateChange = async (event) => {
    event.preventDefault();
    if (!dateChangeTarget) return;
    const { id, startDate, endDate, halfDay, reason } = dateChangeTarget;
    if (!startDate || !endDate || endDate < startDate) {
      setMessage({ error: 'End date must be on or after start date.' });
      return;
    }
    const d1 = new Date(`${startDate}T12:00:00Z`);
    const d2 = new Date(`${endDate}T12:00:00Z`);
    const span = Math.round((d2 - d1) / 86400000) + 1;
    const days = halfDay && span === 1 ? 0.5 : span;
    const ok = await run(
      () => apiClient.post(`/v1/leaves/${encodeURIComponent(id)}/date-change-request`, {
        startDate,
        endDate,
        days,
        reason,
      }),
      'Date change request submitted for approval. Your original approved leave remains preserved until reviewed.'
    );
    if (ok) setDateChangeTarget(null);
  };

  const columns = [
    { key: 'leaveType', label: 'Type' },
    { key: 'dates', label: 'Dates', render: (r) => (r.startDate === r.endDate ? r.startDate : `${r.startDate} to ${r.endDate}`) },
    { key: 'days', label: 'Days', numeric: true },
    { key: 'reason', label: 'Reason' },
    { key: 'status', label: 'Status', render: (r) => <><Tag>{r.status}</Tag>{r.reviewComment && <span className="sh-sub">{r.reviewComment}</span>}</> },
    {
      key: 'action',
      label: 'Action',
      render: (r) => {
        if (r.status === 'Pending') {
          return <Button disabled={saving} onClick={() => withdraw(r)}>Withdraw</Button>;
        }
        if (r.status === 'Approved') {
          if (r.endDate < todayIso) {
            return <span className="sh-sub">Completed</span>;
          }
          return (
            <div className="sh-row">
              <Button disabled={saving} onClick={() => openDateChange(r)}>Change dates</Button>
              <Button tone="danger" disabled={saving} onClick={() => cancelApproved(r)}>Cancel</Button>
            </div>
          );
        }
        return '—';
      },
    },
  ];

  return (
    <div className="sh-stack">
      <Message {...message} />
      <Panel title="My leave balance" actions={!form && <Button tone="primary" onClick={() => setForm(EMPTY)}>Apply for leave</Button>}>
        <div className="sh-grid">
          {LEAVE_TYPES.filter(([key]) => data.balances[key]).map(([key, label]) => {
            const { available, total, used } = data.balances[key];
            return (
              <div className="sh-stat" key={key}>
                <strong>{total == null ? 'No limit' : available}</strong>
                <span>{label}{total == null ? `, ${used ?? 0} used` : `, ${used ?? 0} of ${total} used`}</span>
              </div>
            );
          })}
        </div>
      </Panel>
      {form && (
        <Panel title="Apply for leave" level={3}>
          <form className="sh-grid" onSubmit={apply}>
            <Field label="Type">
              <select value={form.leaveType} onChange={set('leaveType')}>{LEAVE_TYPES.map(([key, label]) => <option key={key}>{label}</option>)}</select>
            </Field>
            <Field label="From"><input required type="date" value={form.startDate} onChange={set('startDate')} /></Field>
            <Field label="To"><input required type="date" min={form.startDate} value={form.endDate} onChange={set('endDate')} /></Field>
            {fullDays === 1 && <label className="sh-row"><input type="checkbox" checked={form.halfDay} onChange={set('halfDay')} /> Half day</label>}
            <Field label="Reason" wide><textarea required minLength={2} value={form.reason} onChange={set('reason')} /></Field>
            <div className="sh-wide sh-stack">
              <p className="sh-note">{days} working day{days === 1 ? '' : 's'}. Weekends and company holidays are not counted.</p>
              <div className="sh-row">
                <Button type="submit" tone="primary" disabled={saving}>{saving ? 'Sending…' : 'Send request'}</Button>
                <Button onClick={() => setForm(null)}>Cancel</Button>
              </div>
            </div>
          </form>
        </Panel>
      )}
      {dateChangeTarget && (
        <Panel title={`Request date change (${dateChangeTarget.leaveType})`} level={3}>
          <form className="sh-grid" onSubmit={submitDateChange}>
            <p className="sh-note sh-wide">
              Current approved dates: <strong>{dateChangeTarget.currentStart}</strong> to <strong>{dateChangeTarget.currentEnd}</strong> ({dateChangeTarget.currentDays} day{Number(dateChangeTarget.currentDays) === 1 ? '' : 's'}). Submitting creates a pending reapproval request and preserves the original approved record.
            </p>
            <Field label="New From">
              <input
                required
                type="date"
                value={dateChangeTarget.startDate}
                onChange={(e) => setDateChangeTarget((prev) => ({ ...prev, startDate: e.target.value }))}
              />
            </Field>
            <Field label="New To">
              <input
                required
                type="date"
                min={dateChangeTarget.startDate}
                value={dateChangeTarget.endDate}
                onChange={(e) => setDateChangeTarget((prev) => ({ ...prev, endDate: e.target.value }))}
              />
            </Field>
            {dateChangeTarget.startDate && dateChangeTarget.startDate === dateChangeTarget.endDate && (
              <label className="sh-row">
                <input
                  type="checkbox"
                  checked={Boolean(dateChangeTarget.halfDay)}
                  onChange={(e) => setDateChangeTarget((prev) => ({ ...prev, halfDay: e.target.checked }))}
                />{' '}
                Half day
              </label>
            )}
            <Field label="Reason for date change" wide>
              <textarea
                required
                minLength={2}
                value={dateChangeTarget.reason}
                onChange={(e) => setDateChangeTarget((prev) => ({ ...prev, reason: e.target.value }))}
              />
            </Field>
            <div className="sh-wide sh-row">
              <Button type="submit" tone="primary" disabled={saving}>{saving ? 'Submitting…' : 'Submit change request'}</Button>
              <Button onClick={() => setDateChangeTarget(null)}>Close</Button>
            </div>
          </form>
        </Panel>
      )}
      <Panel title="My leave requests">
        <DataTable columns={columns} rows={data.requests} loading={loading} error={error} empty="You have not applied for leave." />
      </Panel>
    </div>
  );
}
