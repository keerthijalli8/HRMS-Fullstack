import React, { useState } from 'react';
import { apiClient } from '../api/index.js';
import { useLiveData } from '../hooks/useLiveData.js';
import { Button, DataTable, Field, Message, Panel, Tag } from './ui.jsx';

const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

function addDays(isoDate, days) {
  const date = new Date(`${isoDate}T12:00:00`);
  date.setDate(date.getDate() + days);
  return date.toLocaleDateString('en-CA');
}

function mondayOf(isoDate) {
  const day = new Date(`${isoDate}T12:00:00`).getDay();
  return addDays(isoDate, day === 0 ? -6 : 1 - day);
}

const emptyForm = () => ({ weekStart: mondayOf(new Date().toLocaleDateString('en-CA')), hours: DAY_NAMES.map(() => ''), reason: '' });
const COLUMNS = [
  { key: 'weekStart', label: 'Week from' },
  { key: 'weekEnd', label: 'To' },
  { key: 'totalHours', label: 'Hours', numeric: true },
  { key: 'status', label: 'Status', render: (row) => <Tag>{row.status}</Tag> },
  { key: 'reviewComment', label: 'Comment', render: (row) => row.reviewComment || '—' },
];

/** The signed-in person's own weekly hours. The reviewer sees them in their dashboard. */
export default function MyTimesheet({ currentUserId }) {
  const load = async () => ((await apiClient.get('/v1/timesheets')).data || []).filter((row) => row.employeeId === currentUserId);
  const { data, loading, error, reload } = useLiveData(load, ['timesheets']);
  const [form, setForm] = useState(emptyForm);
  const [message, setMessage] = useState({});
  const [saving, setSaving] = useState(false);

  const entries = DAY_NAMES
    .map((day, index) => ({ day, date: addDays(form.weekStart, index), hours: Number(form.hours[index]) || 0 }))
    .filter((entry) => entry.hours > 0);
  const totalHours = entries.reduce((sum, entry) => sum + entry.hours, 0);

  const submit = async (event) => {
    event.preventDefault();
    if (!entries.length) return setMessage({ error: 'Enter the hours for at least one day.' });
    setSaving(true);
    try {
      await apiClient.post('/v1/timesheets', { weekStart: form.weekStart, weekEnd: addDays(form.weekStart, 6), totalHours, entries, reason: form.reason });
      setForm(emptyForm());
      setMessage({ success: 'Your timesheet was sent for approval.' });
      await reload();
    } catch (err) {
      setMessage({ error: err.message });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="sh-stack">
      <Panel title="My timesheet" note="Enter your hours for each day. Your manager is asked to approve the week.">
        <form onSubmit={submit} className="sh-stack">
          <div className="sh-grid">
            <Field label="Week starting (Monday)">
              <input required type="date" value={form.weekStart} onChange={(e) => e.target.value && setForm((v) => ({ ...v, weekStart: mondayOf(e.target.value) }))} />
            </Field>
            <Field label="Note"><input value={form.reason} onChange={(e) => setForm((v) => ({ ...v, reason: e.target.value }))} /></Field>
          </div>
          <div className="sh-days">
            {DAY_NAMES.map((day, index) => (
              <Field key={day} label={`${day} ${addDays(form.weekStart, index).slice(8)}`}>
                <input
                  type="number" min="0" max="24" step="0.25" value={form.hours[index]}
                  onChange={(e) => setForm((v) => ({ ...v, hours: v.hours.map((h, i) => (i === index ? e.target.value : h)) }))}
                />
              </Field>
            ))}
          </div>
          <Message {...message} />
          <div className="sh-row">
            <Button type="submit" tone="primary" disabled={saving}>{saving ? 'Sending…' : 'Submit timesheet'}</Button>
            <span>Total: {totalHours} hours</span>
          </div>
        </form>
      </Panel>
      <Panel title="Sent timesheets" level={3}>
        <DataTable columns={COLUMNS} rows={data} loading={loading} error={error} empty="You have not sent a timesheet yet." />
      </Panel>
    </div>
  );
}
