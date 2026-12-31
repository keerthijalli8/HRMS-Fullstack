import React, { useState } from 'react';
import { apiClient } from '../api/index.js';
import { useLiveData } from '../hooks/useLiveData.js';
import { Button, DataTable, Field, Message, Panel, Tag } from './ui.jsx';
import { appConfirm, appPrompt } from '../components/AppDialog.jsx';

const TOPICS = ['shifts', 'employees'];
const WEEK_OFF = 'WO';
const isoToday = () => new Date().toLocaleDateString('en-CA');

export function addDays(isoDate, days) {
  const date = new Date(`${isoDate}T12:00:00`);
  date.setDate(date.getDate() + days);
  return date.toLocaleDateString('en-CA');
}

export function mondayOf(isoDate) {
  const day = new Date(`${isoDate}T12:00:00`).getDay();
  return addDays(isoDate, day === 0 ? -6 : 1 - day);
}

const dayLabel = (isoDate) => new Date(`${isoDate}T12:00:00`).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' });
const loadShifts = async () => (await apiClient.get('/v1/shifts?includeInactive=true')).data || [];
const loadSwaps = async () => ((await apiClient.get('/v1/shifts/swaps')).data || []).filter((row) => row.status !== 'Withdrawn');

function RosterTable({ start, shifts, currentUserId }) {
  const load = async () => (await apiClient.get(`/v1/shifts/roster?start=${start}&end=${addDays(start, 6)}`));
  const { data, loading, error, reload } = useLiveData(load, TOPICS, { data: [], dates: [] });
  const [edits, setEdits] = useState({});
  const [department, setDepartment] = useState('');
  const [message, setMessage] = useState({});
  const [saving, setSaving] = useState(false);

  const dates = Array.from({ length: 7 }, (_, index) => addDays(start, index));
  const people = data.data.filter((p) => !department || p.department === department);
  const departments = [...new Set(data.data.map((p) => p.department).filter(Boolean))].sort();
  const editKey = (id, date) => `${id}|${date}`;
  const codeOn = (person, date) => edits[editKey(person.employeeId, date)] ?? person.days[date]?.code ?? '';
  const changed = Object.keys(edits).length;

  const setCell = (person, date, code) => setEdits((prev) => {
    const next = { ...prev };
    if (person.days[date]?.code === code) delete next[editKey(person.employeeId, date)];
    else next[editKey(person.employeeId, date)] = code;
    return next;
  });

  const fillWeek = (person, code) => dates.forEach((date) => {
    if (date >= isoToday() && codeOn(person, date) !== WEEK_OFF) setCell(person, date, code);
  });

  const copyLastWeek = async () => {
    setMessage({});
    try {
      const last = await apiClient.get(`/v1/shifts/roster?start=${addDays(start, -7)}&end=${addDays(start, -1)}`);
      const days = Object.fromEntries(last.data.map((p) => [p.employeeId, p.days]));
      people.forEach((person) => dates.forEach((date) => {
        const code = days[person.employeeId]?.[addDays(date, -7)]?.code;
        if (code && date >= isoToday()) setCell(person, date, code);
      }));
      setMessage({ success: 'Last week was copied. Publish to save it.' });
    } catch (err) {
      setMessage({ error: err.message });
    }
  };

  const publish = async () => {
    setSaving(true);
    try {
      await apiClient.post('/v1/shifts/roster', {
        days: Object.entries(edits).map(([key, shiftCode]) => {
          const [employeeId, date] = key.split('|');
          return { employeeId, date, shiftCode };
        }),
      });
      await reload();
      setEdits({});
      setMessage({ success: 'The roster was published. Everyone affected was notified.' });
    } catch (err) {
      setMessage({ error: err.message });
    } finally {
      setSaving(false);
    }
  };

  const options = [...shifts.filter((s) => s.isActive).map((s) => [s.code, s.name]), [WEEK_OFF, 'Week off']];
  const select = (person, date) => (
    <select
      className="sh-select"
      aria-label={`${person.name}, ${dayLabel(date)}`}
      disabled={date < isoToday() || person.employeeId === currentUserId}
      value={codeOn(person, date)}
      onChange={(e) => setCell(person, date, e.target.value)}
      style={edits[editKey(person.employeeId, date)] ? { borderColor: 'var(--accent)' } : undefined}
    >
      {!options.some(([code]) => code === codeOn(person, date)) && <option value={codeOn(person, date)}>{codeOn(person, date)}</option>}
      {options.map(([code, name]) => <option key={code} value={code} title={name}>{code}</option>)}
    </select>
  );

  const columns = [
    { key: 'name', label: 'Employee', render: (p) => <>{p.name}<span className="sh-sub">{p.designation}</span></> },
    ...dates.map((date) => ({ key: date, label: dayLabel(date), render: (p) => select(p, date) })),
    {
      key: 'week',
      label: 'Whole week',
      render: (p) => (
        <select className="sh-select" aria-label={`${p.name}, whole week`} value="" disabled={p.employeeId === currentUserId} onChange={(e) => fillWeek(p, e.target.value)}>
          <option value="">Choose</option>
          {options.filter(([code]) => code !== WEEK_OFF).map(([code]) => <option key={code}>{code}</option>)}
        </select>
      ),
    },
  ];

  return (
    <>
      <div className="sh-row" style={{ marginBottom: 14 }}>
        <select className="sh-select" aria-label="Department" value={department} onChange={(e) => setDepartment(e.target.value)}>
          <option value="">All departments</option>
          {departments.map((name) => <option key={name}>{name}</option>)}
        </select>
        <Button onClick={copyLastWeek}>Copy last week</Button>
        <Button tone="primary" disabled={!changed || saving} onClick={publish}>{saving ? 'Publishing…' : `Publish${changed ? ` ${changed} change${changed === 1 ? '' : 's'}` : ''}`}</Button>
        {changed > 0 && <Button onClick={() => setEdits({})}>Discard</Button>}
      </div>
      <Message {...message} />
      <DataTable columns={columns} rows={people.map((p) => ({ ...p, id: p.employeeId }))} loading={loading} error={error} empty="There is nobody on this roster." />
    </>
  );
}

function Roster({ currentUserId }) {
  const { data: shifts } = useLiveData(loadShifts, TOPICS);
  const [start, setStart] = useState(() => mondayOf(isoToday()));
  return (
    <Panel
      title={`Week of ${dayLabel(start)}`}
      note="Employees see a change as soon as you publish it. Past days cannot be changed."
      actions={(
        <>
          <Button onClick={() => setStart(addDays(start, -7))}>Previous week</Button>
          <Button onClick={() => setStart(mondayOf(isoToday()))}>This week</Button>
          <Button onClick={() => setStart(addDays(start, 7))}>Next week</Button>
        </>
      )}
    >
      <RosterTable key={start} start={start} shifts={shifts} currentUserId={currentUserId} />
    </Panel>
  );
}

function Requests({ currentUserId }) {
  const { data, loading, error, reload } = useLiveData(loadSwaps, TOPICS);
  const [message, setMessage] = useState({});

  const review = async (row, status) => {
    const comment = status === 'Rejected'
      ? await appPrompt(`Why is ${row.requesterName}'s request being rejected?`, '', {
          title: "Reject Shift Swap",
          inputLabel: "Rejection Reason",
          confirmLabel: "Reject",
          required: true,
        })
      : '';
    if (status === 'Rejected' && !comment?.trim()) return;
    try {
      await apiClient.post(`/v1/shifts/swaps/${encodeURIComponent(row.id)}/review`, { status, comment });
      setMessage({ success: `${row.requesterName}'s request was ${status.toLowerCase()}.` });
      await reload();
    } catch (err) {
      setMessage({ error: err.message });
    }
  };

  const columns = [
    { key: 'requesterName', label: 'Employee', render: (r) => <>{r.requesterName}<span className="sh-sub">{r.requesterRole}</span></> },
    { key: 'date', label: 'Date' },
    { key: 'currentShift', label: 'Now' },
    { key: 'requestedShift', label: 'Wants', render: (r) => <>{r.requestedShift}{r.swapWithId && <span className="sh-sub">Swap with {r.swapWithName}</span>}</> },
    { key: 'reason', label: 'Reason' },
    { key: 'status', label: 'Status', render: (r) => <Tag>{r.status}</Tag> },
    {
      key: 'action',
      label: '',
      render: (r) => r.status === 'Pending' && r.employeeId !== currentUserId && (
        <div className="sh-row">
          <Button tone="primary" onClick={() => review(r, 'Approved')}>Approve</Button>
          <Button tone="danger" onClick={() => review(r, 'Rejected')}>Reject</Button>
        </div>
      ),
    },
  ];
  return (
    <Panel title="Shift change requests" note="Approving a request changes the roster for that day.">
      <Message {...message} />
      <DataTable columns={columns} rows={data} loading={loading} error={error} empty="There are no shift requests." />
    </Panel>
  );
}

const EMPTY_SHIFT = { name: '', code: '', startTime: '09:00', endTime: '18:00', breakMinutes: 60, graceMinutes: 15, weeklyOffs: 'Saturday, Sunday' };

function ShiftForm({ shift, onSaved, onCancel }) {
  const [form, setForm] = useState({ ...EMPTY_SHIFT, ...shift });
  const [error, setError] = useState('');
  const set = (key) => (e) => setForm((prev) => ({ ...prev, [key]: e.target.value }));

  const submit = async (event) => {
    event.preventDefault();
    const { name, code, startTime, endTime, weeklyOffs } = form;
    const body = { name, startTime, endTime, weeklyOffs, breakMinutes: Number(form.breakMinutes), graceMinutes: Number(form.graceMinutes) };
    try {
      if (shift?.id) await apiClient.patch(`/v1/shifts/${encodeURIComponent(shift.id)}`, body);
      else await apiClient.post('/v1/shifts', { ...body, code });
      onSaved(`${name} was saved.`);
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <form className="sh-grid" onSubmit={submit} style={{ marginBottom: 14 }}>
      <Field label="Name"><input required value={form.name} onChange={set('name')} /></Field>
      <Field label="Code (2 to 4 letters)"><input required disabled={Boolean(shift?.id)} pattern="[A-Za-z]{2,4}" value={form.code} onChange={set('code')} /></Field>
      <Field label="Start"><input required type="time" value={form.startTime} onChange={set('startTime')} /></Field>
      <Field label="End"><input required type="time" value={form.endTime} onChange={set('endTime')} /></Field>
      <Field label="Break (minutes)"><input type="number" min="0" max="240" value={form.breakMinutes} onChange={set('breakMinutes')} /></Field>
      <Field label="Late after (minutes)"><input type="number" min="0" max="120" value={form.graceMinutes} onChange={set('graceMinutes')} /></Field>
      <Field label="Weekly days off"><input value={form.weeklyOffs} onChange={set('weeklyOffs')} /></Field>
      <div className="sh-wide sh-stack">
        <Message error={error} />
        <div className="sh-row">
          <Button type="submit" tone="primary">Save shift</Button>
          <Button onClick={onCancel}>Cancel</Button>
        </div>
      </div>
    </form>
  );
}

function ShiftTypes() {
  const { data, loading, error, reload } = useLiveData(loadShifts, TOPICS);
  const [editing, setEditing] = useState(null);
  const [message, setMessage] = useState({});

  const act = async (action, success) => {
    try {
      await action();
      setMessage({ success });
      await reload();
    } catch (err) {
      setMessage({ error: err.message });
    }
  };
  const path = (shift) => `/v1/shifts/${encodeURIComponent(shift.id)}`;

  const columns = [
    { key: 'code', label: 'Code' },
    { key: 'name', label: 'Shift' },
    { key: 'time', label: 'Time', render: (s) => `${s.startTime} to ${s.endTime}` },
    { key: 'breakMinutes', label: 'Break', numeric: true, render: (s) => `${s.breakMinutes} min` },
    { key: 'weeklyOffs', label: 'Days off' },
    { key: 'isActive', label: 'Status', render: (s) => <Tag>{s.isActive ? 'Active' : 'Inactive'}</Tag> },
    {
      key: 'action',
      label: '',
      render: (s) => (
        <div className="sh-row">
          <Button onClick={() => setEditing(s)}>Edit</Button>
          <Button onClick={() => act(() => apiClient.patch(path(s), { isActive: s.isActive ? 0 : 1 }), `${s.name} is now ${s.isActive ? 'inactive' : 'active'}.`)}>{s.isActive ? 'Deactivate' : 'Activate'}</Button>
          <Button tone="danger" onClick={async () => (await appConfirm(`Delete ${s.name}?`, { title: "Delete Shift", confirmLabel: "Delete", destructive: true })) && act(() => apiClient.delete(path(s)), `${s.name} was deleted.`)}>Delete</Button>
        </div>
      ),
    },
  ];
  return (
    <Panel title="Shifts" actions={!editing && <Button tone="primary" onClick={() => setEditing(EMPTY_SHIFT)}>Add a shift</Button>}>
      {editing && (
        <ShiftForm
          key={editing.id || 'new'}
          shift={editing}
          onCancel={() => setEditing(null)}
          onSaved={(success) => { setEditing(null); setMessage({ success }); reload(); }}
        />
      )}
      <Message {...message} />
      <DataTable columns={columns} rows={data} loading={loading} error={error} empty="No shifts have been set up." />
    </Panel>
  );
}

/** Weekly roster, shift requests and shift types for HR, Admin and managers. */
export default function ShiftRoster({ currentUserId }) {
  const [tab, setTab] = useState('roster');
  const tabs = [['roster', 'Roster'], ['requests', 'Requests'], ['shifts', 'Shifts']];
  return (
    <div className="sh-stack">
      <nav className="sh-row" aria-label="Shifts and roster">
        {tabs.map(([id, label]) => <Button key={id} active={tab === id} onClick={() => setTab(id)}>{label}</Button>)}
      </nav>
      {tab === 'roster' && <Roster currentUserId={currentUserId} />}
      {tab === 'requests' && <Requests currentUserId={currentUserId} />}
      {tab === 'shifts' && <ShiftTypes />}
    </div>
  );
}
