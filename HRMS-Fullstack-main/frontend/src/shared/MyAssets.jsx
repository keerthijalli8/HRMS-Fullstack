import React from 'react';
import { apiClient } from '../api/index.js';
import { useLiveData } from '../hooks/useLiveData.js';
import { DataTable, Panel, Tag } from './ui.jsx';

const loadAssets = async () => (await apiClient.get('/v1/it/assets?mine=true')).data || [];

const COLUMNS = [
  { key: 'name', label: 'Item' },
  { key: 'assetTag', label: 'Asset tag' },
  { key: 'category', label: 'Type' },
  { key: 'serialNumber', label: 'Serial number' },
  { key: 'status', label: 'Status', render: (a) => <Tag>{a.status}</Tag> },
];

/** Company equipment IT has assigned to the signed-in person. */
export default function MyAssets() {
  const { data, loading, error } = useLiveData(loadAssets, ['it_assets']);
  return (
    <Panel title="My company equipment" note="Items assigned to you by IT." level={3}>
      <DataTable columns={COLUMNS} rows={data} loading={loading} error={error} empty="No equipment is assigned to you." />
    </Panel>
  );
}
