import React, { useState } from 'react';
import { apiClient } from '../api/index.js';
import { useLiveData } from '../hooks/useLiveData.js';
import { Button, DataTable, Field, Message, Panel, Tag } from './ui.jsx';

const loadMeetings = async () => (await apiClient.get('/v1/meetings')).data || [];
const loadPeople = async () => ((await apiClient.get('/v1/employees')).data || []).filter((p) => p.isActive !== false);
const today = () => new Date().toLocaleDateString('en-CA');
const EMPTY = { title: '', date: '', startTime: '10:00', endTime: '10:30', location: '', link: '', agenda: '', attendees: [] };

function safeLink(link) {
  return /^https?:\/\//i.test(link || '') ? link : '';
}

function MeetingForm({ onSaved, onCancel }) {
  const { data: people, error: peopleError } = useLiveData(loadPeople, ['employees']);
  const [form, setForm] = useState({ ...EMPTY, date: today() });
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const set = (key) => (e) => setForm((prev) => ({ ...prev, [key]: e.target.value }));

  const togglePerson = (id) => setForm((prev) => ({
    ...prev,
    attendees: prev.attendees.includes(id) ? prev.attendees.filter((x) => x !== id) : [...prev.attendees, id],
  }));

  const submit = async (event) => {
    event.preventDefault();
    if (!form.location.trim() && !form.link.trim()) return setError('Add a location or a video link.');
    if (form.link.trim() && !safeLink(form.link.trim())) return setError('The video link must start with http:// or https://.');
    if (form.endTime <= form.startTime) return setError('The end time must be after the start time.');
    setSaving(true);
    setError('');
    try {
      await apiClient.post('/v1/meetings', { ...form, attendees: form.attendees.map((id) => ({ id })) });
      return onSaved(`"${form.title}" is scheduled. Everyone invited has been notified.`);
    } catch (err) {
      return setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Panel title="Schedule a meeting" level={3}>
      <form className="sh-grid" onSubmit={submit}>
        <Field label="Title" wide><input required value={form.title} onChange={set('title')} /></Field>
        <Field label="Date"><input required type="date" min={today()} value={form.date} onChange={set('date')} /></Field>
        <Field label="Start"><input required type="time" value={form.startTime} onChange={set('startTime')} /></Field>
        <Field label="End"><input required type="time" value={form.endTime} onChange={set('endTime')} /></Field>
        <Field label="Location"><input value={form.location} onChange={set('location')} /></Field>
        <Field label="Video link"><input value={form.link} onChange={set('link')} placeholder="https://" /></Field>
        <Field label="Agenda" wide><textarea value={form.agenda} onChange={set('agenda')} /></Field>
        <div className="sh-field sh-wide">
          Invite (leave empty to invite everyone in your area)
          <div className="sh-checks">
            {people.map((p) => (
              <label key={p.id}>
                <input type="checkbox" checked={form.attendees.includes(p.id)} onChange={() => togglePerson(p.id)} />
                {p.name}
              </label>
            ))}
          </div>
        </div>
        <div className="sh-wide sh-stack">
          <Message error={error || peopleError} />
          <div className="sh-row">
            <Button type="submit" tone="primary" disabled={saving}>{saving ? 'Saving…' : 'Schedule meeting'}</Button>
            <Button onClick={onCancel}>Cancel</Button>
          </div>
        </div>
      </form>
    </Panel>
  );
}

/** Company meetings. Meetings made in any dashboard appear for everyone invited. */
export default function Meetings({ canSchedule = false }) {
  const { data, loading, error, reload } = useLiveData(loadMeetings, ['meetings']);
  const [creating, setCreating] = useState(false);
  const [showPast, setShowPast] = useState(false);
  const [success, setSuccess] = useState('');
  const rows = data.filter((m) => showPast || (m.date >= today() && m.status !== 'Completed'));

  const columns = [
    { key: 'title', label: 'Meeting', render: (m) => <>{m.title}{m.agenda && <span className="sh-sub">{m.agenda}</span>}</> },
    { key: 'date', label: 'When', render: (m) => <>{m.date}<span className="sh-sub">{m.startTime} to {m.endTime}</span></> },
    {
      key: 'location',
      label: 'Where',
      render: (m) => <>{m.location || (safeLink(m.link) ? '' : '—')}{safeLink(m.link) && <a className="sh-sub" href={safeLink(m.link)} target="_blank" rel="noreferrer">Join video call</a>}</>,
    },
    { key: 'organizerName', label: 'Organised by' },
    { key: 'attendees', label: 'Invited', render: (m) => <span title={m.attendees.map((a) => a.name).join(', ')}>{m.attendees.length}</span> },
    { key: 'status', label: 'Status', render: (m) => <Tag>{m.status}</Tag> },
  ];

  return (
    <div className="sh-stack">
      <Message success={success} />
      {creating && (
        <MeetingForm
          onCancel={() => setCreating(false)}
          onSaved={(text) => { setCreating(false); setSuccess(text); reload(); }}
        />
      )}
      <Panel
        title="Meetings"
        actions={(
          <>
            <Button active={showPast} aria-pressed={showPast} onClick={() => setShowPast((v) => !v)}>Show past meetings</Button>
            {canSchedule && !creating && <Button tone="primary" onClick={() => { setSuccess(''); setCreating(true); }}>Schedule a meeting</Button>}
          </>
        )}
      >
        <DataTable columns={columns} rows={rows} loading={loading} error={error} empty="No upcoming meetings." />
      </Panel>
    </div>
  );
}
