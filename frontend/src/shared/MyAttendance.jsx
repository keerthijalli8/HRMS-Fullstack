import React, { useState } from 'react';
import { apiClient } from '../api/index.js';
import { useLiveData } from '../hooks/useLiveData.js';
import { Button, DataTable, Field, Message, Panel, Tag } from './ui.jsx';

const ISSUES = ['Missed check-in', 'Missed check-out', 'Wrong time', 'Worked at a client site'];
const WFH_REQUEST = 'Work from home request';
const EMPTY = { workDate: '', issueType: ISSUES[0], correctedCheckIn: '', correctedCheckOut: '', reason: '' };

const localDate = (date) => date.toLocaleDateString('en-CA');
const shiftMonth = (month, by) => {
  const [year, index] = month.split('-').map(Number);
  return localDate(new Date(year, index - 1 + by, 1)).slice(0, 7);
};
const monthName = (month) => new Date(`${month}-01T00:00:00`).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' });

async function loadMonth(employeeId, month) {
  const [year, index] = month.split('-').map(Number);
  const lastDay = `${month}-${String(new Date(year, index, 0).getDate()).padStart(2, '0')}`;
  const query = `employeeId=${encodeURIComponent(employeeId)}`;
  const [records, corrections, holidays] = await Promise.all([
    apiClient.get(`/v1/attendance?${query}&fromDate=${month}-01&toDate=${lastDay}`),
    apiClient.get(`/v1/attendance/regularizations?${query}`),
    apiClient.get('/v1/holidays'),
  ]);
  return {
    records: records.data || [],
    corrections: corrections.data || [],
    holidays: new Map((holidays.data || []).map((h) => [String(h.date).slice(0, 10), h.title])),
  };
}

function monthDays(month, { records, holidays }) {
  const byDate = new Map(records.map((r) => [r.workDate, r]));
  const today = localDate(new Date());
  const [year, index] = month.split('-').map(Number);
  const days = [];
  for (let day = 1; day <= new Date(year, index, 0).getDate(); day += 1) {
    const date = `${month}-${String(day).padStart(2, '0')}`;
    if (date > today) break;
    const record = byDate.get(date);
    const weekend = [0, 6].includes(new Date(year, index - 1, day).getDay());
    let status = record?.status;
    if (!status) {
      if (holidays.has(date)) status = holidays.get(date);
      else if (weekend) status = 'Weekly off';
      else status = date === today ? 'Not checked in' : 'No record';
    }
    days.unshift({ id: date, date, checkIn: record?.checkIn, checkOut: record?.checkOut, breakMinutes: record?.breakMinutes, workMode: record?.workMode, status });
  }
  return days;
}

/** The signed-in person's own attendance for a month, and requests to correct it. */
export default function MyAttendance({ currentUserId }) {
  const [month, setMonth] = useState(localDate(new Date()).slice(0, 7));
  const { data, loading, error, reload } = useLiveData(
    () => loadMonth(currentUserId, month),
    // The month is part of the list so that choosing another month loads it.
    ['attendance', 'holidays', month],
    { records: [], corrections: [], holidays: new Map() }
  );
  const [form, setForm] = useState(null);
  const [message, setMessage] = useState({});
  const [saving, setSaving] = useState(false);
  const set = (key) => (e) => setForm((prev) => ({ ...prev, [key]: e.target.value }));

  const submit = async (event) => {
    event.preventDefault();
    setSaving(true);
    setMessage({});
    try {
      await apiClient.post('/v1/attendance/regularizations', {
        ...form,
        correctedCheckIn: form.correctedCheckIn || null,
        correctedCheckOut: form.correctedCheckOut || null,
      });
      setForm(null);
      setMessage({ success: 'Your request was sent for approval.' });
      await reload();
    } catch (err) {
      setMessage({ error: err.message || 'Your request could not be sent.' });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="sh-stack">
      <Message {...message} />
      {form && (
        <Panel title={form.issueType === WFH_REQUEST ? 'Ask to work from home' : 'Ask for a correction'} level={3}>
          <form className="sh-grid" onSubmit={submit}>
            {form.issueType === WFH_REQUEST ? (
              <Field label="Date"><input required type="date" min={localDate(new Date())} value={form.workDate} onChange={set('workDate')} /></Field>
            ) : (
              <>
                <Field label="Date"><input required type="date" max={localDate(new Date())} value={form.workDate} onChange={set('workDate')} /></Field>
                <Field label="What went wrong"><select value={form.issueType} onChange={set('issueType')}>{ISSUES.map((i) => <option key={i}>{i}</option>)}</select></Field>
                <Field label="Correct check-in"><input type="time" value={form.correctedCheckIn} onChange={set('correctedCheckIn')} /></Field>
                <Field label="Correct check-out"><input type="time" value={form.correctedCheckOut} onChange={set('correctedCheckOut')} /></Field>
              </>
            )}
            <Field label="Reason" wide><textarea required minLength={2} value={form.reason} onChange={set('reason')} /></Field>
            <div className="sh-wide sh-row">
              <Button type="submit" tone="primary" disabled={saving}>{saving ? 'Sending…' : 'Send'}</Button>
              <Button onClick={() => setForm(null)}>Cancel</Button>
            </div>
          </form>
        </Panel>
      )}
      <Panel
        title={`My attendance, ${monthName(month)}`}
        actions={(
          <>
            <Button onClick={() => setMonth(shiftMonth(month, -1))}>Previous month</Button>
            <Button disabled={month >= localDate(new Date()).slice(0, 7)} onClick={() => setMonth(shiftMonth(month, 1))}>Next month</Button>
            <Button onClick={() => setForm({ ...EMPTY, issueType: WFH_REQUEST })}>Ask to work from home</Button>
            <Button tone="primary" onClick={() => setForm(EMPTY)}>Ask for a correction</Button>
          </>
        )}
      >
        <DataTable
          rows={monthDays(month, data)}
          loading={loading}
          error={error}
          empty="Nothing recorded this month."
          columns={[
            { key: 'date', label: 'Date', render: (r) => new Date(`${r.date}T00:00:00`).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' }) },
            { key: 'checkIn', label: 'Check-in', render: (r) => r.checkIn || '—' },
            { key: 'checkOut', label: 'Check-out', render: (r) => r.checkOut || '—' },
            { key: 'breakMinutes', label: 'Break', numeric: true, render: (r) => (r.breakMinutes ? `${r.breakMinutes} min` : '—') },
            { key: 'workMode', label: 'Work mode', render: (r) => r.workMode || '—' },
            { key: 'status', label: 'Status', render: (r) => <Tag>{r.status}</Tag> },
            {
              key: 'fix',
              label: 'Action',
              render: (r) => <Button onClick={() => setForm({ ...EMPTY, workDate: r.date, issueType: r.checkIn && !r.checkOut ? ISSUES[1] : ISSUES[0] })}>Correct</Button>,
            },
          ]}
        />
      </Panel>
      <Panel title="My requests">
        <DataTable
          rows={data.corrections}
          empty="You have not sent a request."
          columns={[
            { key: 'workDate', label: 'Date' },
            { key: 'issueType', label: 'Request' },
            { key: 'times', label: 'Correct times', render: (r) => (r.correctedCheckIn || r.correctedCheckOut ? `${r.correctedCheckIn || '—'} to ${r.correctedCheckOut || '—'}` : '—') },
            { key: 'reason', label: 'Reason' },
            { key: 'status', label: 'Status', render: (r) => <><Tag>{r.status}</Tag>{r.reviewComment && <span className="sh-sub">{r.reviewComment}</span>}</> },
          ]}
        />
      </Panel>
    </div>
  );
}
