import React from 'react';
import { useAuth } from '../../../auth/AuthContext.jsx';
import { apiClient } from '../../../api/index.js';
import { useLiveData } from '../../../hooks/useLiveData.js';
import Meetings from '../../../shared/Meetings.jsx';
import MyTimesheet from '../../../shared/MyTimesheet.jsx';
import { DataTable, Panel, Tag } from '../../../shared/ui.jsx';

const loadProjects = async () => (await apiClient.get('/v1/projects')).data || [];
const PROJECT_COLUMNS = [
  { key: 'name', label: 'Project' },
  { key: 'department', label: 'Department' },
  { key: 'leadName', label: 'Lead' },
  { key: 'targetDate', label: 'Target date' },
  { key: 'status', label: 'Status', render: (row) => <Tag>{row.status}</Tag> },
  { key: 'progress', label: 'Progress', numeric: true, render: (row) => `${row.progress ?? 0}%` },
];

function MyProjects() {
  const { data, loading, error } = useLiveData(loadProjects, ['projects']);
  return (
    <Panel title="Projects" note="Projects you work on or lead.">
      <DataTable columns={PROJECT_COLUMNS} rows={data} loading={loading} error={error} empty="You are not on a project yet." />
    </Panel>
  );
}

export function Workspace({ mode = 'projects' }) {
  const { user } = useAuth();
  if (mode === 'meetings') return <Meetings />;
  if (mode === 'timesheets') return <MyTimesheet currentUserId={user?.employeeId} />;
  return <MyProjects />;
}

export default Workspace;
