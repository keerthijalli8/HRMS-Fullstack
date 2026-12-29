import React, { useState } from 'react';
import { apiClient } from '../api/index.js';
import { useLiveData } from '../hooks/useLiveData.js';
import { TICKET_CATEGORIES, TICKET_PRIORITIES, TICKET_STATUSES } from '../utils/recordValues.js';
import { Button, DataTable, Field, Message, Panel, Tag } from './ui.jsx';

const loadTickets = async () => (await apiClient.get('/v1/support/tickets')).data || [];
const EMPTY = { subject: '', category: TICKET_CATEGORIES[0], priority: 'Medium', description: '' };

function TicketForm({ onSaved, onCancel }) {
  const [form, setForm] = useState(EMPTY);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const set = (key) => (e) => setForm((prev) => ({ ...prev, [key]: e.target.value }));

  const submit = async (event) => {
    event.preventDefault();
    setSaving(true);
    setError('');
    try {
      const res = await apiClient.post('/v1/support/tickets', form);
      onSaved(res.id);
    } catch (err) {
      setError(err.message);
      setSaving(false);
    }
  };

  return (
    <Panel title="Raise a ticket" level={3}>
      <form className="sh-grid" onSubmit={submit}>
        <Field label="Subject" wide><input required minLength={2} value={form.subject} onChange={set('subject')} /></Field>
        <Field label="Category">
          <select value={form.category} onChange={set('category')}>{TICKET_CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select>
        </Field>
        <Field label="Priority">
          <select value={form.priority} onChange={set('priority')}>{TICKET_PRIORITIES.map((c) => <option key={c}>{c}</option>)}</select>
        </Field>
        <Field label="What do you need help with?" wide><textarea required minLength={2} value={form.description} onChange={set('description')} /></Field>
        <div className="sh-wide sh-stack">
          <Message error={error} />
          <div className="sh-row">
            <Button type="submit" tone="primary" disabled={saving}>{saving ? 'Sending…' : 'Send ticket'}</Button>
            <Button onClick={onCancel}>Cancel</Button>
          </div>
        </div>
      </form>
    </Panel>
  );
}

function TicketDetail({ ticket, canManage, onChanged, onClose }) {
  const [reply, setReply] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const update = async (changes) => {
    setSaving(true);
    setError('');
    try {
      await apiClient.patch(`/v1/support/tickets/${encodeURIComponent(ticket.id)}`, changes);
      setReply('');
      await onChanged();
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Panel
      title={ticket.subject}
      note={`${ticket.employeeName}, ${ticket.category}, opened ${ticket.created}`}
      level={3}
      actions={(
        <>
          {canManage && (
            <>
              <select className="sh-select" aria-label="Status" disabled={saving} value={ticket.status} onChange={(e) => update({ status: e.target.value })}>
                {TICKET_STATUSES.map((s) => <option key={s}>{s}</option>)}
              </select>
              <select className="sh-select" aria-label="Priority" disabled={saving} value={ticket.priority} onChange={(e) => update({ priority: e.target.value })}>
                {TICKET_PRIORITIES.map((s) => <option key={s}>{s}</option>)}
              </select>
            </>
          )}
          {!canManage && ticket.status === 'Resolved' && <Button disabled={saving} onClick={() => update({ status: 'Closed' })}>Close ticket</Button>}
          <Button onClick={onClose}>Back to list</Button>
        </>
      )}
    >
      <ul className="sh-thread">
        {ticket.messages.map((m, index) => (
          <li key={m.id || index}><span className="sh-sub">{m.sender}, {String(m.time || '').slice(0, 16).replace('T', ' ')}</span>{m.text}</li>
        ))}
      </ul>
      <Message error={error} />
      {ticket.status !== 'Closed' && (
        <form className="sh-stack" onSubmit={(e) => { e.preventDefault(); if (reply.trim()) update({ replyText: reply.trim() }); }}>
          <Field label="Reply"><textarea value={reply} onChange={(e) => setReply(e.target.value)} /></Field>
          <div className="sh-row"><Button type="submit" tone="primary" disabled={saving || !reply.trim()}>Send reply</Button></div>
        </form>
      )}
    </Panel>
  );
}

/** Help desk tickets. HR, Admin and IT see the company queue, everyone else sees their own. */
export default function SupportTickets({ canManage = false }) {
  const { data, loading, error, reload } = useLiveData(loadTickets, ['tickets']);
  const [creating, setCreating] = useState(false);
  const [openId, setOpenId] = useState('');
  const [filter, setFilter] = useState('All');
  const [success, setSuccess] = useState('');
  const ticket = data.find((t) => t.id === openId);
  const rows = data.filter((t) => filter === 'All' || t.status === filter);

  if (ticket) return <div className="sh-stack"><TicketDetail key={ticket.id} ticket={ticket} canManage={canManage} onChanged={reload} onClose={() => setOpenId('')} /></div>;

  const columns = [
    { key: 'subject', label: 'Ticket', render: (t) => <>{t.subject}<span className="sh-sub">{t.id}</span></> },
    ...(canManage ? [{ key: 'employeeName', label: 'Raised by' }] : []),
    { key: 'category', label: 'Category' },
    { key: 'priority', label: 'Priority', render: (t) => <Tag>{t.priority}</Tag> },
    { key: 'status', label: 'Status', render: (t) => <Tag>{t.status}</Tag> },
    { key: 'assignedTo', label: 'Handled by' },
    { key: 'lastUpdate', label: 'Updated' },
    { key: 'open', label: '', render: (t) => <Button onClick={() => setOpenId(t.id)}>Open</Button> },
  ];

  return (
    <div className="sh-stack">
      <Message success={success} />
      {creating && (
        <TicketForm
          onCancel={() => setCreating(false)}
          onSaved={(id) => { setCreating(false); setSuccess(`Ticket ${id} was sent.`); reload(); }}
        />
      )}
      <Panel
        title={canManage ? 'Support tickets' : 'My support tickets'}
        actions={(
          <>
            <select className="sh-select" aria-label="Status filter" value={filter} onChange={(e) => setFilter(e.target.value)}>
              {['All', ...TICKET_STATUSES].map((s) => <option key={s}>{s}</option>)}
            </select>
            {!creating && <Button tone="primary" onClick={() => { setSuccess(''); setCreating(true); }}>Raise a ticket</Button>}
          </>
        )}
      >
        <DataTable columns={columns} rows={rows} loading={loading} error={error} empty="No tickets here." />
      </Panel>
    </div>
  );
}
