/**
 * Single-month payroll selection and aggregation helpers (BUG-017).
 * Keeps KPI totals, status badges, and processing summaries scoped to one selected month.
 */

export const PROCESSED_PAYROLL_STATUSES = ["Disbursed", "Paid"];

export function isPayrollProcessedStatus(status) {
  return PROCESSED_PAYROLL_STATUSES.includes(String(status || "").trim());
}

export function getAvailablePayrollMonths(payrollList = []) {
  const seen = new Set();
  const months = [];
  for (const row of Array.isArray(payrollList) ? payrollList : []) {
    const label = String(row?.month || "").trim();
    if (label && !seen.has(label)) {
      seen.add(label);
      months.push(label);
    }
  }
  return months;
}

export function resolveActivePayrollMonth(selectedPayMonth, availableMonths = [], fallbackMonth = "") {
  const cleanSelected = String(selectedPayMonth || "").trim();
  if (cleanSelected && availableMonths.includes(cleanSelected)) {
    return cleanSelected;
  }
  return availableMonths[0] || fallbackMonth;
}

export function filterPayrollByMonth(payrollList = [], activeMonth = "") {
  if (!Array.isArray(payrollList) || payrollList.length === 0) return [];
  const target = String(activeMonth || "").trim();
  if (!target) return [payrollList[0]];
  const matched = payrollList.filter((row) => String(row?.month || "").trim() === target);
  return matched.length > 0 ? matched : [payrollList[0]];
}

export function computeMonthTotals(monthRows = []) {
  return (Array.isArray(monthRows) ? monthRows : []).reduce(
    (acc, employee) => {
      acc.gross += Number(employee?.totalEarnings || 0);
      acc.deductions += Number(employee?.totalDeductions || 0);
      acc.net += Number(employee?.net || 0);
      acc.epf += Number(employee?.epf || 0);
      acc.pt += Number(employee?.pt || 0);
      acc.tds += Number(employee?.tds || 0);
      acc.lop += Number(employee?.leaveDeduction || 0);
      acc.bonus += Number(employee?.bonus || 0);
      return acc;
    },
    {
      gross: 0,
      deductions: 0,
      net: 0,
      epf: 0,
      pt: 0,
      tds: 0,
      lop: 0,
      bonus: 0,
    }
  );
}
