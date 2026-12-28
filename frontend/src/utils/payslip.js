/** One reading of a saved payslip for every dashboard. */
const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' });

export const formatRupees = (value) => money.format(Number(value) || 0);

function lines(group) {
  if (Array.isArray(group)) {
    return group.map((item) => ({ label: item.label || item.name, amount: Number(item.amount ?? item.value) || 0 }));
  }
  return Object.entries(group || {}).map(([label, amount]) => ({ label, amount: Number(amount) || 0 }));
}

export function readPayslip(slip) {
  const breakdown = slip?.breakdown || {};
  const attendance = breakdown.attendance || {};
  return {
    id: slip.id,
    month: slip.payPeriod,
    status: slip.status,
    createdAt: slip.createdAt,
    gross: Number(slip.grossSalary) || 0,
    deductionsTotal: Number(slip.totalDeductions) || 0,
    net: Number(slip.netSalary) || 0,
    earnings: lines(breakdown.earnings).filter((line) => line.amount),
    deductions: lines(breakdown.deductions).filter((line) => line.amount),
    employerContributions: lines(breakdown.employerContributions).filter((line) => line.amount),
    lopDays: Number(breakdown.lopDays ?? attendance.effectiveLopDays) || 0,
    payableDays: attendance.eligiblePayableDays ?? null,
    periodDays: attendance.periodDays ?? null,
    department: breakdown.department || '',
    designation: breakdown.designation || '',
  };
}
