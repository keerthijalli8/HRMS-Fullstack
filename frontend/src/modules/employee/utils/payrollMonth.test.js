import { describe, expect, it } from "vitest";
import {
  computeMonthTotals,
  filterPayrollByMonth,
  getAvailablePayrollMonths,
  isPayrollProcessedStatus,
  resolveActivePayrollMonth,
} from "./payrollMonth.js";

const SAMPLE_SLIPS = [
  {
    id: "EMP-101",
    month: "December 2026",
    totalEarnings: 100000,
    totalDeductions: 12000,
    net: 88000,
    epf: 3600,
    pt: 200,
    tds: 8200,
    leaveDeduction: 0,
    bonus: 5000,
    status: "Paid",
  },
  {
    id: "EMP-101",
    month: "November 2026",
    totalEarnings: 90000,
    totalDeductions: 10000,
    net: 80000,
    epf: 3600,
    pt: 200,
    tds: 6200,
    leaveDeduction: 1000,
    bonus: 0,
    status: "Disbursed",
  },
  {
    id: "EMP-101",
    month: "October 2026",
    totalEarnings: 90000,
    totalDeductions: 9000,
    net: 81000,
    epf: 3600,
    pt: 200,
    tds: 5200,
    leaveDeduction: 0,
    bonus: 0,
    status: "Processed",
  },
];

describe("BUG-017 single-month payroll helpers", () => {
  it("extracts unique available payroll months in order", () => {
    const withDup = [...SAMPLE_SLIPS, { ...SAMPLE_SLIPS[0] }];
    expect(getAvailablePayrollMonths(withDup)).toEqual([
      "December 2026",
      "November 2026",
      "October 2026",
    ]);
  });

  it("defaults to the first available month and switches when a valid month is selected", () => {
    const months = getAvailablePayrollMonths(SAMPLE_SLIPS);
    expect(resolveActivePayrollMonth("", months, "January 2027")).toBe("December 2026");
    expect(resolveActivePayrollMonth("November 2026", months, "January 2027")).toBe("November 2026");
    expect(resolveActivePayrollMonth("Invalid Month", months, "January 2027")).toBe("December 2026");
    expect(resolveActivePayrollMonth("", [], "January 2027")).toBe("January 2027");
  });

  it("computes totals strictly for the single selected month without aggregating all months", () => {
    const decRows = filterPayrollByMonth(SAMPLE_SLIPS, "December 2026");
    const novRows = filterPayrollByMonth(SAMPLE_SLIPS, "November 2026");

    expect(decRows).toHaveLength(1);
    expect(computeMonthTotals(decRows)).toMatchObject({
      gross: 100000,
      deductions: 12000,
      net: 88000,
      bonus: 5000,
      lop: 0,
    });

    expect(novRows).toHaveLength(1);
    expect(computeMonthTotals(novRows)).toMatchObject({
      gross: 90000,
      deductions: 10000,
      net: 80000,
      bonus: 0,
      lop: 1000,
    });
  });

  it("returns empty rows and zero totals when no payslips exist", () => {
    expect(filterPayrollByMonth([], "December 2026")).toEqual([]);
    expect(computeMonthTotals([])).toMatchObject({ gross: 0, deductions: 0, net: 0 });
  });

  it("recognizes both Paid and Disbursed as processed payroll statuses", () => {
    expect(isPayrollProcessedStatus("Paid")).toBe(true);
    expect(isPayrollProcessedStatus("Disbursed")).toBe(true);
    expect(isPayrollProcessedStatus("Processed")).toBe(false);
    expect(isPayrollProcessedStatus("Draft")).toBe(false);
    expect(isPayrollProcessedStatus("")).toBe(false);
  });
});
