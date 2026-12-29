import React, { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../../auth/AuthContext.jsx';
import { useToast } from '../../context/ToastContext.jsx';
import { Button } from '../ui.jsx';
import Payslips from './Payslips.jsx';
import { PayrollLifecyclePanel } from './PayRuns.jsx';
import { ReimbursementsView } from './Reimbursements.jsx';
import { SalaryStructuresView } from './SalaryStructures.jsx';

const TABS = [['runs', 'Pay runs'], ['structures', 'Salary structures'], ['payslips', 'Payslips'], ['reimbursements', 'Reimbursements']];

/**
 * Payroll for HR and Admin. Both dashboards show this one page, and every amount is
 * calculated and stored on the server, so they always see the same runs and payslips.
 */
export default function Payroll() {
  const { user } = useAuth();
  const { showToast } = useToast();
  const [params, setParams] = useSearchParams();
  const [cycle, setCycle] = useState(() => new Date().toLocaleString('en-US', { month: 'long', year: 'numeric' }));
  const tab = TABS.some(([id]) => id === params.get('tab')) ? params.get('tab') : 'runs';
  const open = (id) => setParams({ tab: id });

  return (
    <div className="sh-stack">
      <nav className="sh-row" aria-label="Payroll">
        {TABS.map(([id, label]) => (
          <Button key={id} active={id === tab} aria-current={id === tab ? 'page' : undefined} onClick={() => open(id)}>{label}</Button>
        ))}
      </nav>
      {tab === 'runs' && (
        <PayrollLifecyclePanel selectedCycle={cycle} onCycleChange={setCycle} currentUser={user} onTriggerToast={showToast} onViewPayslips={() => open('payslips')} />
      )}
      {tab === 'structures' && <SalaryStructuresView onTriggerToast={showToast} />}
      {tab === 'payslips' && <Payslips />}
      {tab === 'reimbursements' && <ReimbursementsView onTriggerToast={showToast} />}
    </div>
  );
}
