import React, { useMemo, useState } from 'react';
import { useLiveData } from '../../hooks/useLiveData.js';
import { formatRupees, readPayslip } from '../../utils/payslip.js';
import { Button, DataTable, Message, Panel, Tag } from '../ui.jsx';
import { downloadPayslipPdf, listPayslips } from './payrollApi.js';

const load = async () => ((await listPayslips())?.data || []).map((slip) => ({
  ...readPayslip(slip),
  employeeId: slip.employeeId,
  employeeName: slip.employeeName || slip.employeeId,
}));

/** Every payslip of the company, for HR and Admin. */
export default function Payslips() {
  const { data: slips, loading, error } = useLiveData(load, ['payroll']);
  const [month, setMonth] = useState('');
  const [search, setSearch] = useState('');
  const [downloadError, setDownloadError] = useState('');

  const months = useMemo(() => [...new Set(slips.map((slip) => slip.month))], [slips]);
  const query = search.trim().toLowerCase();
  const rows = slips.filter((slip) => (!month || slip.month === month)
    && (!query || `${slip.employeeName} ${slip.employeeId} ${slip.department}`.toLowerCase().includes(query)));

  const download = async (slip) => {
    setDownloadError('');
    try {
      await downloadPayslipPdf(slip.id, `Payslip ${slip.employeeId} ${slip.month}.pdf`);
    } catch (err) {
      setDownloadError(err?.message || 'The payslip PDF could not be downloaded.');
    }
  };

  const filters = (
    <>
      <input className="sh-input" type="search" aria-label="Search employee" placeholder="Search employee" value={search} onChange={(e) => setSearch(e.target.value)} />
      <select className="sh-select" aria-label="Pay month" value={month} onChange={(e) => setMonth(e.target.value)}>
        <option value="">All months</option>
        {months.map((name) => <option key={name} value={name}>{name}</option>)}
      </select>
    </>
  );

  return (
    <Panel title="Payslips" note="Employees see a payslip once its pay run is approved." actions={filters}>
      <Message error={downloadError} />
      <DataTable
        loading={loading}
        error={error}
        rows={rows}
        empty="No payslips match. Calculate a pay run to create them."
        columns={[
          { key: 'employeeName', label: 'Employee', render: (slip) => <>{slip.employeeName}<span className="sh-sub">{slip.employeeId}</span></> },
          { key: 'month', label: 'Month' },
          { key: 'gross', label: 'Gross', numeric: true, render: (slip) => formatRupees(slip.gross) },
          { key: 'deductionsTotal', label: 'Deductions', numeric: true, render: (slip) => formatRupees(slip.deductionsTotal) },
          { key: 'net', label: 'Net pay', numeric: true, render: (slip) => formatRupees(slip.net) },
          { key: 'status', label: 'Status', render: (slip) => <Tag>{slip.status}</Tag> },
          { key: 'id', label: 'PDF', render: (slip) => <Button onClick={() => download(slip)}>Download</Button> },
        ]}
      />
    </Panel>
  );
}
