import React, { useState } from 'react';
import { apiClient } from '../api/index.js';
import { useLiveData } from '../hooks/useLiveData.js';
import { Button, DataTable, Field, Message, Panel, Tag } from './ui.jsx';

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
  const [message, setMessage] = useState({});
  const [saving, setSaving] = useState(false);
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
  const withdraw = (row) => {
    if (!window.confirm(`Withdraw your ${row.leaveType} request?`)) return;
    run(() => apiClient.post(`/v1/leaves/${encodeURIComponent(row.id)}/withdraw`), 'Your request was withdrawn.');
  };

  const columns = [
    { key: 'leaveType', label: 'Type' },
    { key: 'dates', label: 'Dates', render: (r) => (r.startDate === r.endDate ? r.startDate : `${r.startDate} to ${r.endDate}`) },
    { key: 'days', label: 'Days', numeric: true },
    { key: 'reason', label: 'Reason' },
    { key: 'status', label: 'Status', render: (r) => <><Tag>{r.status}</Tag>{r.reviewComment && <span className="sh-sub">{r.reviewComment}</span>}</> },
    { key: 'action', label: 'Action', render: (r) => (r.status === 'Pending' ? <Button disabled={saving} onClick={() => withdraw(r)}>Withdraw</Button> : '—') },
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
      <Panel title="My leave requests">
        <DataTable columns={columns} rows={data.requests} loading={loading} error={error} empty="You have not applied for leave." />
      </Panel>
    </div>
  );
}
