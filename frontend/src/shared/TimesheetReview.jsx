import React, { useState } from 'react';
import { apiClient } from '../api/index.js';
import { useLiveData } from '../hooks/useLiveData.js';
import { Button, DataTable, Message, Panel, Tag } from './ui.jsx';
import { appPrompt } from '../components/AppDialog.jsx';

const loadTimesheets = async () => (await apiClient.get('/v1/timesheets')).data || [];
const FILTERS = ['Pending', 'Approved', 'Rejected', 'All'];

/** Timesheets the signed-in manager or HR user may approve or reject. */
export default function TimesheetReview({ currentUserId }) {
  const { data, loading, error, reload } = useLiveData(loadTimesheets, ['timesheets']);
  const [filter, setFilter] = useState('Pending');
  const [message, setMessage] = useState({});
  const [busyId, setBusyId] = useState('');

  const rows = data.filter((row) => row.employeeId !== currentUserId && (filter === 'All' || row.status === filter));

  const review = async (row, status) => {
    let comment = '';
    if (status === 'Rejected') {
      comment = (await appPrompt(`Why is ${row.employeeName}'s timesheet being rejected?`, '', {
        title: "Reject Timesheet",
        inputLabel: "Rejection Reason",
        confirmLabel: "Reject",
        required: true,
      })) || '';
      if (!comment.trim()) return;
    }
    setBusyId(row.id);
    setMessage({});
    try {
      await apiClient.patch(`/v1/timesheets/${encodeURIComponent(row.id)}/review`, { status, comment });
      setMessage({ success: `${row.employeeName}'s timesheet was ${status.toLowerCase()}.` });
      await reload();
    } catch (err) {
      setMessage({ error: err.message });
    } finally {
      setBusyId('');
    }
  };

  const columns = [
    { key: 'employeeName', label: 'Employee', render: (r) => <>{r.employeeName}<span className="sh-sub">{r.department}</span></> },
    { key: 'weekStart', label: 'Week', render: (r) => <>{r.weekStart} to {r.weekEnd}{r.reason && <span className="sh-sub">{r.reason}</span>}</> },
    {
      key: 'entries',
      label: 'Daily hours',
      render: (r) => (r.entries.length
        ? r.entries.map((e, index) => <span className="sh-sub" key={e.date || e.day || index}>{e.date || e.day}: {e.hours} h{e.note || e.task ? `, ${e.note || e.task}` : ''}</span>)
        : '—'),
    },
    { key: 'totalHours', label: 'Total', numeric: true, render: (r) => `${r.totalHours} h` },
    { key: 'status', label: 'Status', render: (r) => <><Tag>{r.status}</Tag>{r.reviewComment && <span className="sh-sub">{r.reviewComment}</span>}</> },
    {
      key: 'actions',
      label: 'Action',
      render: (r) => (r.status !== 'Pending' ? '—' : (
        <div className="sh-row">
          <Button tone="primary" disabled={busyId === r.id} onClick={() => review(r, 'Approved')}>Approve</Button>
          <Button tone="danger" disabled={busyId === r.id} onClick={() => review(r, 'Rejected')}>Reject</Button>
        </div>
      )),
    },
  ];

  return (
    <div className="sh-stack">
      <Message {...message} />
      <Panel
        title="Timesheets"
        note="Weekly hours submitted by your team."
        actions={FILTERS.map((name) => <Button key={name} active={filter === name} aria-pressed={filter === name} onClick={() => setFilter(name)}>{name}</Button>)}
      >
        <DataTable columns={columns} rows={rows} loading={loading} error={error} empty="No timesheets here." />
      </Panel>
    </div>
  );
}
