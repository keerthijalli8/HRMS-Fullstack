import React, { useState } from 'react';
import { API_BASE, apiClient, buildHeaders } from '../api/client.js';
import { useLiveData } from '../hooks/useLiveData.js';
import { Button, DataTable, Field, Message, Panel, Tag } from './ui.jsx';
import { appConfirm } from '../components/AppDialog.jsx';

const CATEGORIES = ['Identity', 'Employment', 'Education', 'Policies', 'Payroll tax', 'Personal'];
const LIMIT_MB = 5;

const readFile = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result);
  reader.onerror = () => reject(new Error('The file could not be read.'));
  reader.readAsDataURL(file);
});

/** The signed-in person's own documents. HR verifies them in the HR dashboard. */
export default function MyDocuments({ currentUserId }) {
  const load = async () => (await apiClient.get(`/v1/documents?employeeId=${encodeURIComponent(currentUserId)}`)).data || [];
  const { data, loading, error, reload } = useLiveData(load, ['documents']);
  const [category, setCategory] = useState(CATEGORIES[0]);
  const [message, setMessage] = useState({});

  const upload = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    if (!['application/pdf', 'image/jpeg', 'image/png'].includes(file.type)) return setMessage({ error: 'Choose a PDF, JPG or PNG file.' });
    if (file.size > LIMIT_MB * 1024 * 1024) return setMessage({ error: `The file must be smaller than ${LIMIT_MB} MB.` });
    try {
      await apiClient.post('/v1/documents', {
        name: file.name,
        category,
        fileSize: `${Math.max(0.1, file.size / 1048576).toFixed(1)} MB`,
        meta: { originalFileName: file.name, mimeType: file.type, fileDataUrl: await readFile(file) },
      });
      setMessage({ success: `${file.name} was sent to HR for checking.` });
      await reload();
    } catch (err) {
      setMessage({ error: err.message });
    }
  };

  const download = async (doc) => {
    setMessage({});
    try {
      const res = await fetch(`${API_BASE}/v1/documents/${encodeURIComponent(doc.id)}/file?download=true`, { headers: await buildHeaders() });
      if (!res.ok) throw new Error('No file is attached to this document.');
      const url = URL.createObjectURL(await res.blob());
      const link = document.createElement('a');
      link.href = url;
      link.download = doc.name;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setMessage({ error: err.message });
    }
  };

  const remove = async (doc) => {
    if (!(await appConfirm(`Delete ${doc.name}?`, { title: "Delete Document", confirmLabel: "Delete", destructive: true }))) return;
    try {
      await apiClient.delete(`/v1/documents/${encodeURIComponent(doc.id)}`);
      setMessage({ success: `${doc.name} was deleted.` });
      await reload();
    } catch (err) {
      setMessage({ error: err.message });
    }
  };

  const columns = [
    { key: 'name', label: 'Document' },
    { key: 'category', label: 'Type' },
    { key: 'status', label: 'Status', render: (d) => <Tag>{d.status}</Tag> },
    {
      key: 'action',
      label: '',
      render: (d) => (
        <div className="sh-row">
          <Button onClick={() => download(d)}>Download</Button>
          {d.status !== 'Verified' && <Button tone="danger" onClick={() => remove(d)}>Delete</Button>}
        </div>
      ),
    },
  ];

  return (
    <div className="sh-stack">
      <Panel title="My documents" note="Only you, the people who manage your records, and HR can see these.">
        <div className="sh-row" style={{ alignItems: 'flex-end', marginBottom: 14 }}>
          <Field label="Type">
            <select value={category} onChange={(e) => setCategory(e.target.value)}>
              {CATEGORIES.map((name) => <option key={name}>{name}</option>)}
            </select>
          </Field>
          <label className="sh-btn sh-btn-primary">
            Upload a document
            <input type="file" accept="application/pdf,image/jpeg,image/png" onChange={upload} className="sh-file" />
          </label>
        </div>
        <Message {...message} />
        <DataTable columns={columns} rows={data} loading={loading} error={error} empty="You have not uploaded any documents." />
      </Panel>
    </div>
  );
}
