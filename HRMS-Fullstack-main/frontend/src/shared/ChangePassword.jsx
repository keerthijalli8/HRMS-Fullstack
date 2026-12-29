import React, { useState } from 'react';
import { apiClient } from '../api/index.js';
import { useAuth } from '../auth/AuthContext.jsx';
import { Button, Field, Message, Panel } from './ui.jsx';

const EMPTY = { currentPassword: '', newPassword: '', confirm: '' };

/** Changes the signed-in person's password on the server, then asks them to sign in again. */
export default function ChangePassword() {
  const { logout } = useAuth();
  const [form, setForm] = useState(EMPTY);
  const [message, setMessage] = useState({});
  const [saving, setSaving] = useState(false);
  const set = (key) => (e) => setForm((prev) => ({ ...prev, [key]: e.target.value }));

  const submit = async (event) => {
    event.preventDefault();
    if (form.newPassword.length < 8) return setMessage({ error: 'The new password needs at least 8 characters.' });
    if (form.newPassword !== form.confirm) return setMessage({ error: 'The two new passwords do not match.' });
    setSaving(true);
    setMessage({});
    try {
      await apiClient.post('/v1/auth/change-password', { currentPassword: form.currentPassword, newPassword: form.newPassword });
      setForm(EMPTY);
      setMessage({ success: 'Password changed. Please sign in again with the new password.' });
      window.setTimeout(logout, 1500);
    } catch (err) {
      setMessage({ error: err.message });
      setSaving(false);
    }
    return undefined;
  };

  return (
    <Panel title="Change password" note="You will be signed out of every device." level={3}>
      <form className="sh-grid" onSubmit={submit}>
        <Field label="Current password"><input required type="password" autoComplete="current-password" value={form.currentPassword} onChange={set('currentPassword')} /></Field>
        <Field label="New password"><input required type="password" autoComplete="new-password" value={form.newPassword} onChange={set('newPassword')} /></Field>
        <Field label="New password again"><input required type="password" autoComplete="new-password" value={form.confirm} onChange={set('confirm')} /></Field>
        <div className="sh-wide sh-stack">
          <Message {...message} />
          <div className="sh-row"><Button type="submit" tone="primary" disabled={saving}>{saving ? 'Saving…' : 'Change password'}</Button></div>
        </div>
      </form>
    </Panel>
  );
}
