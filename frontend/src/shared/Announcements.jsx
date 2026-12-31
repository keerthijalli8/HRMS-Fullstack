import React, { useState } from 'react';
import { apiClient } from '../api/index.js';
import { useLiveData } from '../hooks/useLiveData.js';
import { Button, DataTable, Field, Message, Panel, Tag } from './ui.jsx';
import { appConfirm } from '../components/AppDialog.jsx';

const STATUSES = ['Published', 'Scheduled', 'Draft', 'Archived'];
const PRIORITIES = ['Normal', 'Important', 'Urgent'];
const CATEGORIES = ['General', 'HR Policy', 'Event', 'Holiday Notice', 'Training', 'Maintenance', 'Emergency'];
const ROLES = [['EMPLOYEE', 'Employees'], ['TEAM_LEAD', 'Team leads'], ['MANAGER', 'Managers'], ['HR', 'HR'], ['IT_ADMIN', 'IT admins'], ['ADMIN', 'Admins']];
const EMPTY = { id: '', title: '', message: '', audience: '', values: [], priority: 'Normal', category: 'General', when: 'now', publishAt: '', expiresAt: '' };
// The server reads each kind of audience from its own list.
const META_KEY = { DEPARTMENTS: 'targetDepartments', EMPLOYEES: 'targetEmployeeIds', ROLES: 'targetRoles', DESIGNATIONS: 'targetDesignations', PROJECTS: 'targetProjects' };

const load = async (teamOnly) => {
  const [announcements, employees, projects] = await Promise.all([
    apiClient.get('/v1/announcements'),
    apiClient.get(teamOnly ? '/v1/employees?taskAssignees=true' : '/v1/employees'),
    teamOnly ? { data: [] } : apiClient.get('/v1/projects'),
  ]);
  return { announcements: announcements.data || [], employees: employees.data || [], projects: projects.data || [] };
};

const toLocalInput = (iso) => {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};
const showWhen = (value) => {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value || '—' : date.toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' });
};

function audienceKind(row) {
  const value = String(row.audience || 'ALL').toUpperCase();
  if (['ALL', 'ALL EMPLOYEES', 'EVERYONE', 'COMPANY'].includes(value)) return 'ALL';
  if (value.includes('SELECTED') || value.includes('TEAM')) return 'EMPLOYEES';
  // Older announcements may hold the name of one department here.
  return Object.keys(META_KEY).find((kind) => value.includes(kind.slice(0, -1))) || 'DEPARTMENTS';
}
const audienceValues = (row) => {
  const chosen = row.meta?.[META_KEY[audienceKind(row)]] || row.meta?.recipients || row.meta?.audience?.values || [];
  const values = chosen.map((v) => (typeof v === 'object' && v ? v.id || v.name : v));
  return values.length || audienceKind(row) !== 'DEPARTMENTS' ? values : [row.audience];
};
const audienceLabel = (row) => {
  const kind = audienceKind(row);
  if (kind === 'ALL') return 'Everyone';
  const values = audienceValues(row);
  if (kind === 'EMPLOYEES') return `${values.length} ${values.length === 1 ? 'person' : 'people'}`;
  return values.map((value) => ROLES.find(([id]) => id === value)?.[1] || value).join(', ') || 'Selected groups';
};

function Checks({ options, values, onChange }) {
  return (
    <div className="sh-checks">
      {options.length === 0 && <span>None available.</span>}
      {options.map(([id, label]) => (
        <label key={id}>
          <input
            type="checkbox"
            checked={values.includes(id)}
            onChange={(e) => onChange(e.target.checked ? [...values, id] : values.filter((v) => v !== id))}
          />
          {label}
        </label>
      ))}
    </div>
  );
}

function Editor({ initial, employees, projects, teamOnly, onSaved, onCancel }) {
  const [form, setForm] = useState(initial);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const set = (key) => (e) => setForm((prev) => ({ ...prev, [key]: e.target.value }));
  const people = employees.map((e) => [e.id, `${e.name}${e.department ? `, ${e.department}` : ''}`]);
  const namesOf = (key) => [...new Set(employees.map((e) => e[key]).filter(Boolean))].sort().map((name) => [name, name]);
  const choices = {
    DEPARTMENTS: namesOf('department'),
    DESIGNATIONS: namesOf('designation'),
    PROJECTS: projects.map((p) => [p.id, p.name || p.title]),
    ROLES,
    EMPLOYEES: people,
  };
  const audiences = teamOnly
    ? [['TEAM', 'My whole team'], ['EMPLOYEES', 'People I choose']]
    : [['ALL', 'Everyone'], ['DEPARTMENTS', 'Departments'], ['ROLES', 'Roles'], ['DESIGNATIONS', 'Job titles'], ['PROJECTS', 'Project teams'], ['EMPLOYEES', 'People I choose']];

  const save = async (asDraft) => {
    const scheduled = !asDraft && form.when === 'later';
    const audience = form.audience === 'TEAM' ? 'EMPLOYEES' : form.audience;
    const values = form.audience === 'TEAM' ? people.map(([id]) => id) : form.values;
    if (audience !== 'ALL' && !values.length) {
      setError('Choose who should receive this announcement.');
      return;
    }
    const body = {
      title: form.title.trim(),
      message: form.message.trim(),
      audience,
      priority: form.priority,
      category: form.category,
      status: asDraft ? 'Draft' : scheduled ? 'Scheduled' : 'Published',
      // Editing a published announcement keeps its original date.
      ...(!form.published && { publishAt: scheduled ? new Date(form.publishAt).toISOString() : new Date().toISOString() }),
      expiresAt: form.expiresAt || (form.id ? '' : null),
      meta: { ...Object.fromEntries(Object.values(META_KEY).map((key) => [key, []])), recipients: [], ...(META_KEY[audience] && { [META_KEY[audience]]: values }) },
    };
    if (!body.title || !body.message) {
      setError('Write a title and a message first.');
      return;
    }
    setSaving(true);
    setError('');
    try {
      if (form.id) await apiClient.patch(`/v1/announcements/${encodeURIComponent(form.id)}`, body);
      else await apiClient.post('/v1/announcements', body);
      onSaved(asDraft ? 'The draft was saved.' : scheduled ? `The announcement will be published on ${showWhen(form.publishAt)}.` : form.published ? 'The announcement was updated.' : 'The announcement was published.', body.status);
    } catch (err) {
      setError(err.message || 'The announcement could not be saved.');
      setSaving(false);
    }
  };

  return (
    <Panel title={form.id ? 'Edit announcement' : 'New announcement'} level={3}>
      <form className="sh-grid" onSubmit={(e) => { e.preventDefault(); save(false); }}>
        <Field label="Title" wide><input required maxLength={200} value={form.title} onChange={set('title')} /></Field>
        <Field label="Message" wide><textarea required value={form.message} onChange={set('message')} /></Field>
        <Field label="Send to">
          <select value={form.audience} onChange={(e) => setForm((prev) => ({ ...prev, audience: e.target.value, values: [] }))}>
            {audiences.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </Field>
        <Field label="Priority"><select value={form.priority} onChange={set('priority')}>{PRIORITIES.map((p) => <option key={p}>{p}</option>)}</select></Field>
        <Field label="Category">
          <select value={form.category} onChange={set('category')}>{[...new Set([...CATEGORIES, form.category])].map((c) => <option key={c}>{c}</option>)}</select>
        </Field>
        {!form.published && <Field label="Publish"><select value={form.when} onChange={set('when')}><option value="now">Now</option><option value="later">At a chosen time</option></select></Field>}
        {form.when === 'later' && <Field label="Publish on"><input required type="datetime-local" value={form.publishAt} onChange={set('publishAt')} /></Field>}
        <Field label="Hide after (optional)"><input type="date" value={form.expiresAt} onChange={set('expiresAt')} /></Field>
        {choices[form.audience] && (
          <div className="sh-wide">
            <Checks
              options={choices[form.audience]}
              values={form.values}
              onChange={(values) => setForm((prev) => ({ ...prev, values }))}
            />
          </div>
        )}
        <div className="sh-wide sh-stack">
          <Message error={error} />
          <div className="sh-row">
            <Button type="submit" tone="primary" disabled={saving}>{form.when === 'later' ? 'Schedule' : form.published ? 'Save changes' : 'Publish'}</Button>
            <Button disabled={saving} onClick={() => save(true)}>Save as draft</Button>
            <Button onClick={onCancel}>Cancel</Button>
          </div>
        </div>
      </form>
    </Panel>
  );
}

/** Write, schedule, edit and remove announcements. Managers (`teamOnly`) send to their own team; `readOnly` only shows them. */
export default function Announcements({ currentUserId, teamOnly = false, readOnly = false }) {
  const { data, loading, error, reload } = useLiveData(() => load(teamOnly), ['announcements', 'employees'], { announcements: [], employees: [], projects: [] });
  const [status, setStatus] = useState('Published');
  const [editing, setEditing] = useState(null);
  const [message, setMessage] = useState({});

  const done = async (text) => { setMessage({ success: text }); await reload(); };
  const run = async (request, text) => {
    try {
      await request();
      await done(text);
    } catch (err) {
      setMessage({ error: err.message || 'This could not be saved.' });
    }
  };
  const url = (row) => `/v1/announcements/${encodeURIComponent(row.id)}`;
  const edit = (row) => {
    setMessage({});
    setEditing({
      id: row.id,
      published: row.status === 'Published',
      title: row.title,
      message: row.message,
      audience: audienceKind(row),
      values: audienceValues(row),
      priority: PRIORITIES.includes(row.priority) ? row.priority : 'Normal',
      category: row.category || 'General',
      when: row.status === 'Scheduled' ? 'later' : 'now',
      publishAt: row.status === 'Scheduled' ? toLocalInput(row.publishAt) : '',
      expiresAt: String(row.expiresAt || '').slice(0, 10),
    });
  };
  const remove = async (row) => {
    if (await appConfirm(`Delete "${row.title}"?`, { title: "Delete Announcement", confirmLabel: "Delete", destructive: true })) run(() => apiClient.delete(url(row)), 'The announcement was deleted.');
  };

  const canChange = (row) => !readOnly && (!teamOnly || row.createdById === currentUserId);
  const count = (name) => data.announcements.filter((a) => a.status === name).length;

  return (
    <div className="sh-stack">
      <Message {...message} />
      {editing && (
        <Editor
          key={editing.id || 'new'}
          initial={editing}
          employees={data.employees.filter((e) => e.id !== currentUserId)}
          projects={data.projects}
          teamOnly={teamOnly}
          onCancel={() => setEditing(null)}
          onSaved={(text, nextStatus) => { setEditing(null); setStatus(nextStatus); done(text); }}
        />
      )}
      <Panel
        title="Announcements"
        actions={!readOnly && (
          <>
            {STATUSES.map((name) => <Button key={name} active={status === name} aria-pressed={status === name} onClick={() => setStatus(name)}>{name} ({count(name)})</Button>)}
            <Button tone="primary" onClick={() => { setMessage({}); setEditing({ ...EMPTY, audience: teamOnly ? 'TEAM' : 'ALL' }); }}>New announcement</Button>
          </>
        )}
      >
        <DataTable
          rows={data.announcements.filter((a) => a.status === status)}
          loading={loading}
          error={error}
          empty="No announcements here."
          columns={[
            { key: 'title', label: 'Announcement', render: (r) => <>{r.title}<span className="sh-sub">{r.message}</span></> },
            { key: 'audience', label: 'Sent to', render: audienceLabel },
            { key: 'priority', label: 'Priority', render: (r) => <Tag>{r.priority}</Tag> },
            { key: 'category', label: 'Category' },
            { key: 'publishAt', label: 'Date', render: (r) => <>{showWhen(r.publishAt || r.createdAt)}{r.expiresAt && <span className="sh-sub">Hidden after {String(r.expiresAt).slice(0, 10)}</span>}</> },
            { key: 'authorName', label: 'From' },
            {
              key: 'actions',
              label: 'Action',
              render: (r) => (canChange(r) ? (
                <div className="sh-row">
                  {r.status !== 'Published' && <Button tone="primary" onClick={() => run(() => apiClient.patch(url(r), { status: 'Published', publishAt: new Date().toISOString() }), 'The announcement was published.')}>Publish now</Button>}
                  <Button onClick={() => edit(r)}>Edit</Button>
                  {r.status === 'Published' && <Button onClick={() => run(() => apiClient.patch(url(r), { status: 'Archived' }), 'The announcement was archived.')}>Archive</Button>}
                  <Button tone="danger" onClick={() => remove(r)}>Delete</Button>
                </div>
              ) : '—'),
            },
          ]}
        />
      </Panel>
    </div>
  );
}
