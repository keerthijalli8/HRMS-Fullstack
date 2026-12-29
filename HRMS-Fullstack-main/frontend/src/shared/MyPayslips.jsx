import React, { useState } from 'react';
import { API_BASE, apiClient, buildHeaders } from '../api/client.js';
import { useLiveData } from '../hooks/useLiveData.js';
import { formatRupees, readPayslip } from '../utils/payslip.js';
import { Button, Message, Panel, Tag } from './ui.jsx';

const loadPayslips = async () => ((await apiClient.get('/v1/payroll/payslips?mine=true')).data || []).map(readPayslip);

async function downloadPdf(slip) {
  const res = await fetch(`${API_BASE}/v1/payroll/payslips/${encodeURIComponent(slip.id)}/pdf`, { headers: await buildHeaders() });
  if (!res.ok) throw new Error('The payslip PDF could not be downloaded.');
  const url = URL.createObjectURL(await res.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = `Payslip ${slip.month}.pdf`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Lines({ title, items, total }) {
  return (
    <div>
      <h3 style={{ margin: '0 0 6px', fontSize: 14, fontWeight: 600 }}>{title}</h3>
      <dl className="sh-lines">
        {items.map((item) => <div key={item.label}><dt>{item.label}</dt><dd>{formatRupees(item.amount)}</dd></div>)}
        <div><dt><strong>Total</strong></dt><dd><strong>{formatRupees(total)}</strong></dd></div>
      </dl>
    </div>
  );
}

/** The signed-in person's own payslips, once HR or Admin has approved the pay run. */
export default function MyPayslips() {
  const { data: slips, loading, error } = useLiveData(loadPayslips, ['payroll']);
  const [selectedId, setSelectedId] = useState('');
  const [downloadError, setDownloadError] = useState('');
  const slip = slips.find((item) => item.id === selectedId) || slips[0];

  const picker = slip && (
    <>
      <select className="sh-select" aria-label="Pay month" value={slip.id} onChange={(e) => setSelectedId(e.target.value)}>
        {slips.map((item) => <option key={item.id} value={item.id}>{item.month}</option>)}
      </select>
      <Button
        tone="primary"
        onClick={() => { setDownloadError(''); downloadPdf(slip).catch((err) => setDownloadError(err.message)); }}
      >
        Download PDF
      </Button>
    </>
  );

  return (
    <div className="sh-stack">
      <Panel title="My payslips" note="A payslip appears here as soon as its pay run is approved." actions={picker}>
        <Message error={error || downloadError} />
        {!slip && !error && <div className="sh-empty">{loading ? 'Loading…' : 'No approved payslips yet.'}</div>}
        {slip && (
          <div className="sh-stack">
            <div className="sh-grid">
              <div className="sh-stat"><span>Net pay</span><strong>{formatRupees(slip.net)}</strong></div>
              <div className="sh-stat"><span>Gross pay</span><strong>{formatRupees(slip.gross)}</strong></div>
              <div className="sh-stat"><span>Deductions</span><strong>{formatRupees(slip.deductionsTotal)}</strong></div>
              <div className="sh-stat"><span>Unpaid leave days</span><strong>{slip.lopDays}</strong></div>
            </div>
            <div className="sh-row"><Tag>{slip.status}</Tag><span className="sh-sub">{slip.month}</span></div>
            <div className="sh-grid">
              <Lines title="Earnings" items={slip.earnings} total={slip.gross} />
              <Lines title="Deductions" items={slip.deductions} total={slip.deductionsTotal} />
            </div>
          </div>
        )}
      </Panel>
    </div>
  );
}
