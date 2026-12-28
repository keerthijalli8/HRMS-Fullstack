import React, { useState } from 'react';
import { apiClient } from '../api/index.js';
import { useLiveData } from '../hooks/useLiveData.js';
import ChangePassword from './ChangePassword.jsx';
import { Button, DataTable, Message, Panel } from './ui.jsx';

const loadSessions = async () => (await apiClient.get('/v1/auth/sessions')).data || [];
const when = (value) => (value ? new Date(value).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : '—');

function ActiveSessions() {
  const { data, loading, error, reload } = useLiveData(loadSessions, ['settings']);
  const [endError, setEndError] = useState('');

  const endSession = async (id) => {
    setEndError('');
    try {
      await apiClient.delete(`/v1/auth/sessions/${encodeURIComponent(id)}`);
      await reload();
    } catch (err) {
      setEndError(err.message);
    }
  };

  const columns = [
    { key: 'createdAt', label: 'Signed in', render: (s) => when(s.createdAt) },
    { key: 'expiresAt', label: 'Ends on its own', render: (s) => when(s.expiresAt) },
    { key: 'action', label: '', render: (s) => <Button tone="danger" onClick={() => endSession(s.id)}>End session</Button> },
  ];
  return (
    <Panel title="Active sessions" note="Places where your account is signed in now." level={3}>
      <Message error={endError} />
      <DataTable columns={columns} rows={data} loading={loading} error={error} empty="No active sessions." />
    </Panel>
  );
}

/** Password and sign-in sessions, the same in every dashboard. */
export default function Security() {
  return (
    <div className="sh-stack">
      <ChangePassword />
      <ActiveSessions />
    </div>
  );
}
