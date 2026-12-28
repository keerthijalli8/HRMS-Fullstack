import React, { useState } from 'react';
import { apiClient } from '../api/index.js';
import { Button, Message } from './ui.jsx';

/** An employee's request for a later deadline. A lead can approve it, which also moves the due date. */
export default function ExtensionRequest({ taskId, request, canDecide = false, onDecided }) {
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  if (!request?.newDate) return null;

  const status = /approved|rejected/i.test(request.status || '') ? request.status : 'Pending';
  const decide = async (decision) => {
    setSaving(true);
    setError('');
    try {
      await apiClient.patch(`/v1/tasks/${encodeURIComponent(taskId)}`, {
        ...(decision === 'Approved' ? { dueDate: request.newDate } : {}),
        meta: { extensionRequested: { ...request, status: decision } },
      });
      await onDecided?.(decision);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="sh-note sh-stack" style={{ gap: 8 }}>
      <span><strong>New deadline requested: {request.newDate}</strong> ({status}). {request.reason}</span>
      <Message error={error} />
      {canDecide && status === 'Pending' && (
        <div className="sh-row">
          <Button tone="primary" disabled={saving} onClick={() => decide('Approved')}>Approve new deadline</Button>
          <Button tone="danger" disabled={saving} onClick={() => decide('Rejected')}>Reject</Button>
        </div>
      )}
    </div>
  );
}
