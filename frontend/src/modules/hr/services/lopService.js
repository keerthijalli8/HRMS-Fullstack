/**
 * Loss of Pay (LOP) Management Service
 * Manual creation, approval workflows, daily rate & deduction calculations,
 * and seamless integration with Payroll and Attendance.
 *
 * CORE REQUIREMENT:
 * LOP must ALWAYS be manually created by HR/Admin.
 * Never automatically marked from attendance logs or leave balance.
 */

import { apiClient, hasBackendSession } from '../../../api/index.js';
import { calculateWorkingDays } from './holidayStore.js';
import { loadAllEmployees } from './teamService.js';
import { POLICY } from '../utils/payrollCalc.js';
import { reportSaveError } from '../../../services/saveErrors.js';
import { currentPayMonth, payMonths } from '../../../shared/payMonths.js';

export const LOP_STORAGE_KEY = "hrms_lop_records_v1";
export const LOP_SALARY_CACHE_KEY = "hrms_lop_salary_map_v1";
export const LOP_EVENT_NAME = "hrms_lop_updated";

const MATRIX_SALARY_KEY = "nexora_matrix_salary_structures_v3";
const LOP_DIVISOR = Number(POLICY?.lopDivisor) > 0 ? Number(POLICY.lopDivisor) : 30;

let lastSyncError = null;

export function getLastLopSyncError() {
  return lastSyncError;
}

function dispatchLopUpdated(records) {
  if (typeof window !== "undefined") {
    try {
      window.dispatchEvent(new CustomEvent(LOP_EVENT_NAME, { detail: { records } }));
    } catch (e) {}
  }
}

function toPositiveNumber(raw) {
  if (raw === null || raw === undefined || typeof raw === "boolean") return 0;
  if (typeof raw === "number") return Number.isFinite(raw) && raw > 0 ? raw : 0;
  const text = String(raw).trim();
  if (!text) return 0;
  const lakhMatch = text.match(/([\d,.]+)\s*(?:lpa|lakhs?|l)\b/i);
  if (lakhMatch) {
    const val = parseFloat(lakhMatch[1].replace(/,/g, ""));
    return Number.isFinite(val) && val > 0 ? val * 100000 : 0;
  }
  const cleaned = text.replace(/[₹,\s]/g, "");
  const num = Number(cleaned);
  return Number.isFinite(num) && num > 0 ? num : 0;
}

function extractMonthlyGrossFromObject(obj) {
  if (!obj || typeof obj !== "object") return 0;
  for (const key of ["grossSalary", "grossMonthly", "gross", "monthlyCTC", "monthlyCtc"]) {
    const val = toPositiveNumber(obj[key]);
    if (val > 0) return val;
  }
  for (const key of ["annualCTC", "annualCtc", "ctc"]) {
    const val = toPositiveNumber(obj[key]);
    if (val > 0) return val / 12;
  }
  for (const key of ["basicSalary", "basic"]) {
    const val = toPositiveNumber(obj[key]);
    if (val > 0) return val;
  }
  return 0;
}

function loadMatrixSalaryMap() {
  try {
    const raw = localStorage.getItem(MATRIX_SALARY_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

export function loadLopSalaryMap() {
  try {
    const raw = localStorage.getItem(LOP_SALARY_CACHE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") return parsed;
    }
  } catch {}
  return {};
}

function saveLopSalaryMap(map) {
  try {
    localStorage.setItem(LOP_SALARY_CACHE_KEY, JSON.stringify(map));
  } catch {}
}

/**
 * Sync active salary structures from PostgreSQL so LOP daily rates & deductions
 * use authoritative server compensation data whenever available.
 */
export async function syncSalaryStructuresForLop() {
  if (!hasBackendSession()) return loadLopSalaryMap();
  try {
    const res = await apiClient.get("/v1/payroll/salary-structures?status=Active");
    const rows = Array.isArray(res?.data) ? res.data : (Array.isArray(res) ? res : []);
    const map = {};
    for (const row of rows) {
      const empId = String(row?.employeeId || row?.employee_id || "").trim();
      if (!empId) continue;
      const monthlyGross = extractMonthlyGrossFromObject(row);
      if (monthlyGross > 0) {
        map[empId] = {
          grossSalary: Number(row.grossSalary || monthlyGross) || monthlyGross,
          basicSalary: Number(row.basicSalary || 0) || 0,
          monthlyCtc: Number(row.monthlyCtc || 0) || 0,
          annualCtc: Number(row.annualCtc || 0) || 0,
          monthlyGross,
        };
      }
    }
    saveLopSalaryMap(map);
    const existing = loadLopRecords();
    if (existing.length > 0) {
      const recalculated = existing.map((r) => normalizeAndRecalcRecord(r, map));
      saveLopRecords(recalculated);
    } else {
      dispatchLopUpdated(existing);
    }
    return map;
  } catch (err) {
    // 401/403/404 are handled gracefully without blanking cached salaries or records
    console.warn("Unable to sync salary structures for LOP:", err?.status || err?.message);
    return loadLopSalaryMap();
  }
}

function normalizeStatus(rawStatus) {
  const s = String(rawStatus || "").trim();
  if (!s) return "Pending Approval";
  if (s.toLowerCase() === "pending" || s.toLowerCase() === "pending approval") return "Pending Approval";
  return s;
}

function resolveEmployeeForRecord(employeeId, employees = null) {
  if (!employeeId) return null;
  const list = Array.isArray(employees) ? employees : loadAllEmployees();
  const target = String(employeeId).trim().toLowerCase();
  return list.find((e) => String(e?.id || e?.employeeId || "").trim().toLowerCase() === target) || null;
}

/**
 * Recompute safe numeric lopDays, dailyRate, and totalDeduction for any LOP record.
 * Never returns NaN or leaves deductions stuck at 0 when salary data is available.
 */
export function resolveLopFinancials(record, salaryMap = null, employees = null) {
  if (!record) return { lopDays: 0, dailyRate: 0, totalDeduction: 0 };

  const rawDays = Number(record.lopDays ?? record.days ?? 0);
  const lopDays = Number.isFinite(rawDays) && rawDays > 0 ? rawDays : 0;

  let dailyRate = toPositiveNumber(record.dailyRate ?? record.daily_rate);
  let totalDeduction = toPositiveNumber(record.totalDeduction ?? record.deductionAmount ?? record.deduction_amount);

  if ((dailyRate <= 0 || totalDeduction <= 0) && lopDays > 0) {
    const emp = resolveEmployeeForRecord(record.employeeId, employees) || {
      id: record.employeeId,
      employeeId: record.employeeId,
      salary: record.salary,
      grossSalary: record.grossSalary,
      monthlyCTC: record.monthlyCTC,
      annualCTC: record.annualCTC,
      basicSalary: record.basicSalary,
    };
    const computedRate = calculateEmployeeDailyRate(emp, salaryMap);
    if (dailyRate <= 0 && computedRate > 0) {
      dailyRate = computedRate;
    }
    if (totalDeduction <= 0 && dailyRate > 0) {
      totalDeduction = Math.round(dailyRate * lopDays);
    } else if (dailyRate <= 0 && totalDeduction > 0) {
      dailyRate = Math.round(totalDeduction / lopDays);
    }
  } else if (totalDeduction <= 0 && dailyRate > 0 && lopDays > 0) {
    totalDeduction = Math.round(dailyRate * lopDays);
  }

  return {
    lopDays: Number(lopDays.toFixed(2)),
    dailyRate: Math.round(dailyRate),
    totalDeduction: Math.round(totalDeduction),
  };
}

function normalizeAndRecalcRecord(r, salaryMap = null, employees = null) {
  const emp = resolveEmployeeForRecord(r.employeeId, employees);
  const financials = resolveLopFinancials(r, salaryMap, employees);
  const status = normalizeStatus(r.status);
  return {
    ...r,
    id: r.id,
    employeeId: r.employeeId,
    employeeName: r.employeeName || emp?.name || r.employeeId,
    department: r.department || emp?.department || emp?.dept || "General",
    designation: r.designation || emp?.designation || emp?.role || "Team Member",
    avatar: r.avatar || emp?.avatar || emp?.profileImage || null,
    payrollMonth: r.payrollMonth || currentPayMonth(),
    fromDate: r.fromDate || "",
    toDate: r.toDate || r.fromDate || "",
    days: financials.lopDays,
    lopDays: financials.lopDays,
    lopType: r.lopType || "Full Day",
    reason: r.reason || "",
    remarks: r.remarks || r.reviewedComment || "",
    dailyRate: financials.dailyRate,
    deductionAmount: financials.totalDeduction,
    totalDeduction: financials.totalDeduction,
    status,
    approvedBy: r.approvedBy || (status === "Approved" ? r.reviewedBy || null : null),
    approvedAt: r.approvedAt || null,
    rejectedBy: r.rejectedBy || (status === "Rejected" ? r.reviewedBy || null : null),
    rejectionReason: r.rejectionReason || (status === "Rejected" ? r.reviewedComment || "" : ""),
    createdBy: r.createdBy || "HR Administrator",
    createdAt: r.createdAt || new Date().toISOString(),
  };
}

export async function syncLopFromApi(params = {}) {
  if (!hasBackendSession()) {
    lastSyncError = null;
    return loadLopRecords();
  }
  try {
    const query = new URLSearchParams();
    if (params.payrollMonth && params.payrollMonth !== "All") query.set("payrollMonth", params.payrollMonth);
    if (params.department && params.department !== "All") query.set("department", params.department);
    if (params.status && params.status !== "All") query.set("status", params.status);
    const qs = query.toString();

    const [lopRes, salaryMap] = await Promise.all([
      apiClient.get(`/v1/payroll/lop${qs ? `?${qs}` : ""}`),
      syncSalaryStructuresForLop().catch(() => loadLopSalaryMap()),
    ]);

    const rows = Array.isArray(lopRes?.data) ? lopRes.data : (Array.isArray(lopRes) ? lopRes : []);
    const employees = loadAllEmployees();
    const mapped = rows.map((r) => normalizeAndRecalcRecord({
      id: r.id,
      employeeId: r.employeeId,
      employeeName: r.employeeName || r.employeeId,
      department: r.department || "General",
      designation: r.designation,
      payrollMonth: r.payrollMonth,
      fromDate: r.fromDate,
      toDate: r.toDate,
      days: Number(r.days ?? r.lopDays ?? 1),
      lopDays: Number(r.lopDays ?? r.days ?? 1),
      lopType: r.lopType || "Full Day",
      reason: r.reason || "",
      remarks: r.remarks || r.reviewedComment || "",
      dailyRate: Number(r.dailyRate || 0),
      deductionAmount: Number(r.deductionAmount ?? r.totalDeduction ?? 0),
      totalDeduction: Number(r.totalDeduction ?? r.deductionAmount ?? 0),
      status: r.status,
      reviewedBy: r.reviewedBy || null,
      reviewedComment: r.reviewedComment || null,
      approvedAt: r.approvedAt || null,
      createdAt: r.createdAt,
      updatedAt: r.updatedAt,
    }, salaryMap, employees));

    lastSyncError = null;
    saveLopRecords(mapped);
    return mapped;
  } catch (e) {
    const code = e?.status;
    if (code === 401) {
      lastSyncError = "Your session expired. Showing cached LOP records — please sign in again to refresh.";
    } else if (code === 403) {
      lastSyncError = e?.data?.message || "You do not have permission to view server LOP records. Showing cached data.";
    } else if (code === 404) {
      lastSyncError = "LOP endpoint was not found (404). Showing cached records.";
    } else {
      lastSyncError = e?.data?.message || e?.message || "Unable to refresh LOP records from server. Showing cached data.";
    }
    console.warn("Unable to sync LOP records from PostgreSQL:", code, lastSyncError);
    const cached = loadLopRecords();
    dispatchLopUpdated(cached);
    return cached;
  }
}

export const LOP_REASONS = [
  "Unapproved Absence",
  "Extended Leave Without Pay",
  "Disciplinary Action",
  "Exhausted Leave Balance",
  "Personal Emergency (Unpaid)",
  "Uninformed Late Entry / Missing Punch",
  "Other Unpaid Leave"
];

export const LOP_TYPES = [
  "Full Day",
  "Half Day (First Half)",
  "Half Day (Second Half)"
];

export const LOP_STATUSES = [
  "Pending Approval",
  "Approved",
  "Processed in Payroll",
  "Rejected",
  "Cancelled"
];

// Helper: Read records from localStorage and normalize financials
export function loadLopRecords() {
  try {
    const raw = localStorage.getItem(LOP_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        const salaryMap = loadLopSalaryMap();
        return parsed.map((r) => normalizeAndRecalcRecord(r, salaryMap));
      }
    }
  } catch (e) {
    console.warn("[lopService] Error loading records:", e);
  }
  return [];
}

// Helper: Save records and notify subscribers
export function saveLopRecords(records) {
  try {
    localStorage.setItem(LOP_STORAGE_KEY, JSON.stringify(Array.isArray(records) ? records : []));
    dispatchLopUpdated(records);
  } catch (e) {
    console.error("[lopService] Failed to save LOP records:", e);
  }
}

// Subscribe to LOP changes
export function subscribeLop(callback) {
  if (typeof window === "undefined") return () => {};
  const handler = () => {
    callback(loadLopRecords());
  };
  window.addEventListener(LOP_EVENT_NAME, handler);
  window.addEventListener("storage", handler);
  return () => {
    window.removeEventListener(LOP_EVENT_NAME, handler);
    window.removeEventListener("storage", handler);
  };
}

/**
 * Calculate standard employee daily rate for LOP calculations.
 * Mirrors backend payroll_service.py & payrollCalc.js: monthlyGross / POLICY.lopDivisor (30).
 * Safely handles SalaryStructure cache, objects, numeric strings, and "₹6.5L" strings without returning NaN.
 */
export function calculateEmployeeDailyRate(employee, salaryMap = null) {
  if (!employee) return 0;

  const empId = String(employee.id || employee.employeeId || "").trim();
  let monthlyGross = 0;

  // 1. Authoritative PostgreSQL active salary structure cache
  const sMap = salaryMap || loadLopSalaryMap();
  if (empId && sMap && sMap[empId]) {
    monthlyGross = toPositiveNumber(sMap[empId].monthlyGross) || extractMonthlyGrossFromObject(sMap[empId]);
  }

  // 2. Direct numeric/string fields on employee record
  if (monthlyGross <= 0) {
    monthlyGross = extractMonthlyGrossFromObject(employee);
  }

  // 3. Nested salary or salary_breakdown object (or string like "₹6.5L" / "65000")
  if (monthlyGross <= 0 && employee.salary !== undefined && employee.salary !== null) {
    if (typeof employee.salary === "object") {
      monthlyGross = extractMonthlyGrossFromObject(employee.salary);
    } else {
      const rawStr = String(employee.salary).trim();
      const val = toPositiveNumber(rawStr);
      if (val > 0) {
        monthlyGross = /lpa|lakh|l\b/i.test(rawStr) || val > 300000 ? val / 12 : val;
      }
    }
  }

  if (monthlyGross <= 0 && employee.salary_breakdown && typeof employee.salary_breakdown === "object") {
    monthlyGross = extractMonthlyGrossFromObject(employee.salary_breakdown);
  }

  // 4. Nested profile JSON fields (if raw backend employee shape is passed)
  if (monthlyGross <= 0 && employee.profile && typeof employee.profile === "object") {
    monthlyGross = extractMonthlyGrossFromObject(employee.profile)
      || extractMonthlyGrossFromObject(employee.profile.salary)
      || extractMonthlyGrossFromObject(employee.profile.salary_breakdown);
  }

  // 5. Fallback to PayrollView matrix salary structure saved locally
  if (monthlyGross <= 0 && empId) {
    const matrixMap = loadMatrixSalaryMap();
    if (matrixMap[empId]) {
      monthlyGross = extractMonthlyGrossFromObject(matrixMap[empId]);
    }
  }

  if (!Number.isFinite(monthlyGross) || monthlyGross <= 0) return 0;
  return Math.round(monthlyGross / LOP_DIVISOR);
}

/**
 * Calculate working LOP days between two dates.
 * Optionally accounts for weekly offs and company holidays via holidayStore.
 */
export function calculateLopDays(fromDate, toDate, lopType = "Full Day", excludeHolidaysPolicy = true, location = "All India") {
  if (!fromDate || !toDate) return 0;
  if (fromDate > toDate) return 0;

  let days = 0;
  if (excludeHolidaysPolicy) {
    days = calculateWorkingDays(fromDate, toDate, location);
  } else {
    const start = new Date(`${fromDate}T00:00:00+05:30`);
    const end = new Date(`${toDate}T00:00:00+05:30`);
    const diffTime = Math.abs(end.getTime() - start.getTime());
    days = Math.ceil(diffTime / (1000 * 60 * 60 * 24)) + 1;
  }

  if (String(lopType || "").includes("Half Day")) {
    return Number((days * 0.5).toFixed(2));
  }

  return Number(days.toFixed(2));
}

/**
 * Filter LOP records
 */
export function getLopRecords(filters = {}) {
  const records = loadLopRecords();
  return records.filter((item) => {
    if (filters.search) {
      const q = filters.search.toLowerCase().trim();
      const matchName = (item.employeeName || "").toLowerCase().includes(q);
      const matchId = (item.employeeId || "").toLowerCase().includes(q);
      const matchLopId = (item.id || "").toLowerCase().includes(q);
      const matchReason = (item.reason || "").toLowerCase().includes(q);
      const matchDept = (item.department || "").toLowerCase().includes(q);
      if (!matchName && !matchId && !matchLopId && !matchReason && !matchDept) return false;
    }

    if (filters.department && filters.department !== "All") {
      if ((item.department || "").toLowerCase() !== filters.department.toLowerCase()) return false;
    }

    if (filters.status && filters.status !== "All") {
      if (item.status !== filters.status) return false;
    }

    if (filters.payrollMonth && filters.payrollMonth !== "All") {
      if ((item.payrollMonth || "").toLowerCase() !== filters.payrollMonth.toLowerCase()) return false;
    }

    if (filters.lopType && filters.lopType !== "All") {
      if (!(item.lopType || "").startsWith(filters.lopType)) return false;
    }

    return true;
  });
}

/**
 * Get LOP summary metrics for Dashboard cards
 */
export function getLopSummary(payrollMonth = currentPayMonth()) {
  const records = loadLopRecords();

  const monthRecords = payrollMonth === "All"
    ? records
    : records.filter((r) => (r.payrollMonth || "").toLowerCase() === String(payrollMonth || "").toLowerCase());

  const approvedOrProcessed = monthRecords.filter(
    (r) => r.status === "Approved" || r.status === "Processed in Payroll"
  );
  const pendingInMonth = monthRecords.filter((r) => r.status === "Pending Approval");

  const totalRecords = monthRecords.length;
  const totalDays = approvedOrProcessed.reduce((acc, r) => acc + (Number(r.lopDays) || 0), 0);
  const totalDeductions = approvedOrProcessed.reduce((acc, r) => acc + (Number(r.totalDeduction) || 0), 0);
  const pendingDeductions = pendingInMonth.reduce((acc, r) => acc + (Number(r.totalDeduction) || 0), 0);
  const pendingApprovals = records.filter((r) => r.status === "Pending Approval").length;
  const approvedRecords = approvedOrProcessed.length;

  return {
    totalRecords,
    totalDays: Number(totalDays.toFixed(1)),
    pendingApprovals,
    pendingInMonthCount: pendingInMonth.length,
    approvedRecords,
    totalDeductions: Math.round(totalDeductions),
    pendingDeductions: Math.round(pendingDeductions),
    totalEstimatedDeductions: Math.round(totalDeductions + pendingDeductions),
    totalRecordsAllTime: records.length,
    allPendingApprovals: pendingApprovals
  };
}

/**
 * Get Monthly statistics for charts and trend cards
 */
export function getMonthlyLopStats() {
  const records = loadLopRecords();
  const monthsMap = new Map();

  const defaultMonths = payMonths(3).reverse();
  defaultMonths.forEach((m) => {
    monthsMap.set(m, { month: m, totalRecords: 0, totalDays: 0, totalDeduction: 0, pendingDeduction: 0, approvedCount: 0 });
  });

  records.forEach((r) => {
    const m = r.payrollMonth || currentPayMonth();
    if (!monthsMap.has(m)) {
      monthsMap.set(m, { month: m, totalRecords: 0, totalDays: 0, totalDeduction: 0, pendingDeduction: 0, approvedCount: 0 });
    }
    const stat = monthsMap.get(m);
    stat.totalRecords++;
    if (r.status === "Approved" || r.status === "Processed in Payroll") {
      stat.totalDays = Number((stat.totalDays + (Number(r.lopDays) || 0)).toFixed(2));
      stat.totalDeduction += Number(r.totalDeduction) || 0;
      stat.approvedCount++;
    } else if (r.status === "Pending Approval") {
      stat.pendingDeduction += Number(r.totalDeduction) || 0;
    }
  });

  return Array.from(monthsMap.values());
}

/**
 * Get Department-wise breakdown for overview & reports
 */
export function getDepartmentLopSummary(payrollMonth = currentPayMonth()) {
  const records = loadLopRecords();
  const filtered = payrollMonth === "All"
    ? records
    : records.filter((r) => (r.payrollMonth || "").toLowerCase() === String(payrollMonth || "").toLowerCase());

  const deptMap = new Map();
  filtered.forEach((r) => {
    const dept = r.department || "Other";
    if (!deptMap.has(dept)) {
      deptMap.set(dept, {
        department: dept,
        affectedEmployees: new Set(),
        totalDays: 0,
        totalDeduction: 0,
        pendingDeduction: 0,
        recordCount: 0
      });
    }
    const d = deptMap.get(dept);
    d.recordCount++;
    d.affectedEmployees.add(r.employeeId);
    if (r.status === "Approved" || r.status === "Processed in Payroll") {
      d.totalDays += Number(r.lopDays) || 0;
      d.totalDeduction += Number(r.totalDeduction) || 0;
    } else if (r.status === "Pending Approval") {
      d.pendingDeduction += Number(r.totalDeduction) || 0;
    }
  });

  return Array.from(deptMap.values()).map((d) => ({
    department: d.department,
    employeeCount: d.affectedEmployees.size,
    totalDays: Number(d.totalDays.toFixed(1)),
    totalDeduction: Math.round(d.totalDeduction),
    pendingDeduction: Math.round(d.pendingDeduction),
    recordCount: d.recordCount
  })).sort((a, b) => (b.totalDeduction + b.pendingDeduction) - (a.totalDeduction + a.pendingDeduction));
}

/**
 * Get pending approvals count for sidebar badge
 */
export function getPendingLopCount() {
  const records = loadLopRecords();
  return records.filter((r) => r.status === "Pending Approval").length;
}

/**
 * Manually Create a new LOP record (HR/Admin/Manager only).
 * Persists to PostgreSQL when a backend session is active before reporting success.
 */
export async function createLopRecord(payload, currentUser) {
  const role = (currentUser?.systemRole || currentUser?.role || "").toLowerCase();
  const isAuthorized =
    role.includes("hr") ||
    role.includes("admin") ||
    role.includes("director") ||
    role.includes("manager");
  if (!isAuthorized) {
    return { ok: false, error: "Unauthorized: Only HR or Admin can manually create LOP records." };
  }

  if (!payload.employeeId) {
    return { ok: false, error: "Please select an employee." };
  }
  if (!payload.fromDate || !payload.toDate) {
    return { ok: false, error: "From Date and To Date are required." };
  }
  if (payload.fromDate > payload.toDate) {
    return { ok: false, error: "From Date cannot be later than To Date." };
  }

  const lopDays = Number(payload.lopDays);
  if (!Number.isFinite(lopDays) || lopDays <= 0) {
    return { ok: false, error: "Calculated LOP Days must be greater than 0." };
  }

  const employees = loadAllEmployees();
  const emp = resolveEmployeeForRecord(payload.employeeId, employees);
  const salaryMap = loadLopSalaryMap();
  const employeeName = emp ? (emp.name || `${emp.firstName || ''} ${emp.lastName || ''}`.trim()) : payload.employeeName || "Employee";
  const department = emp?.department || emp?.dept || payload.department || "General";
  const designation = emp?.designation || emp?.role || payload.designation || "Team Member";
  const avatar = emp?.avatar || emp?.profileImage || null;

  const computedDailyRate = calculateEmployeeDailyRate(emp || payload, salaryMap);
  const dailyRate = Math.round(toPositiveNumber(payload.dailyRate) || computedDailyRate);
  const totalDeduction = Math.round(toPositiveNumber(payload.totalDeduction) || (dailyRate > 0 ? lopDays * dailyRate : 0));

  const creatorName = currentUser?.name
    ? `${currentUser.name} (${currentUser.role || currentUser.systemRole || 'HR'})`
    : "HR Administrator";

  const isDirectApproval = Boolean(payload.directApprove && isAuthorized);
  const payrollMonth = payload.payrollMonth || currentPayMonth();

  if (hasBackendSession()) {
    try {
      const res = await apiClient.post("/v1/payroll/lop", {
        employeeId: payload.employeeId,
        employeeName,
        department,
        payrollMonth,
        fromDate: payload.fromDate,
        toDate: payload.toDate,
        days: Number(lopDays),
        lopType: payload.lopType || "Full Day",
        reason: payload.reason || "Unapproved Absence",
        remarks: (payload.remarks || "").trim() || undefined,
        dailyRate: dailyRate > 0 ? dailyRate : undefined,
        deductionAmount: totalDeduction > 0 ? totalDeduction : 0,
        directApprove: isDirectApproval,
      });

      const serverRow = res?.data || {};
      const persisted = normalizeAndRecalcRecord({
        ...serverRow,
        id: serverRow.id || res?.id,
        employeeId: serverRow.employeeId || payload.employeeId,
        employeeName: serverRow.employeeName || employeeName,
        department: serverRow.department || department,
        designation: serverRow.designation || designation,
        avatar,
        payrollMonth: serverRow.payrollMonth || payrollMonth,
        fromDate: serverRow.fromDate || payload.fromDate,
        toDate: serverRow.toDate || payload.toDate,
        days: Number(serverRow.days ?? lopDays),
        lopDays: Number(serverRow.lopDays ?? serverRow.days ?? lopDays),
        lopType: serverRow.lopType || payload.lopType || "Full Day",
        reason: serverRow.reason || payload.reason || "Unapproved Absence",
        remarks: serverRow.remarks || payload.remarks || "",
        dailyRate: Number(serverRow.dailyRate || dailyRate),
        deductionAmount: Number(serverRow.deductionAmount ?? totalDeduction),
        totalDeduction: Number(serverRow.totalDeduction ?? serverRow.deductionAmount ?? totalDeduction),
        status: serverRow.status || (isDirectApproval ? "Approved" : "Pending"),
        createdBy: creatorName,
        createdAt: serverRow.createdAt || new Date().toISOString(),
        approvedBy: serverRow.status === "Approved" || isDirectApproval ? creatorName : null,
        approvedAt: serverRow.approvedAt || (isDirectApproval ? new Date().toISOString() : null),
      }, salaryMap, employees);

      const records = loadLopRecords().filter((item) => item.id !== persisted.id);
      saveLopRecords([persisted, ...records]);
      lastSyncError = null;
      return { ok: true, record: persisted };
    } catch (err) {
      reportSaveError('Loss of pay record')(err);
      const message =
        err?.data?.message ||
        err?.data?.error ||
        err?.message ||
        "Failed to save LOP record to server.";
      return { ok: false, error: message };
    }
  }

  // Offline / local dev fallback (no backend session)
  const records = loadLopRecords();
  const newId = `LOP-${new Date().getFullYear()}-${String(records.length + 1).padStart(3, '0')}`;
  const newRecord = normalizeAndRecalcRecord({
    id: newId,
    employeeId: payload.employeeId,
    employeeName,
    department,
    designation,
    avatar,
    fromDate: payload.fromDate,
    toDate: payload.toDate,
    lopType: payload.lopType || "Full Day",
    lopDays,
    excludeHolidaysPolicy: payload.excludeHolidaysPolicy !== false,
    dailyRate,
    totalDeduction,
    reason: payload.reason || "Unapproved Absence",
    remarks: payload.remarks || "",
    payrollMonth,
    attachment: payload.attachment || null,
    attachmentSize: payload.attachmentSize || null,
    status: isDirectApproval ? "Approved" : "Pending Approval",
    createdBy: creatorName,
    createdAt: new Date().toISOString(),
    approvedBy: isDirectApproval ? creatorName : null,
    approvedAt: isDirectApproval ? new Date().toISOString() : null
  }, salaryMap, employees);

  saveLopRecords([newRecord, ...records]);
  return { ok: true, record: newRecord };
}

/**
 * Approve a pending LOP record
 */
export async function approveLopRecord(id, currentUser) {
  const records = loadLopRecords();
  const index = records.findIndex((r) => r.id === id);
  if (index === -1) {
    return { ok: false, error: "LOP record not found." };
  }

  const approverName = currentUser?.name
    ? `${currentUser.name} (${currentUser.role || currentUser.systemRole || 'HR'})`
    : "HR Manager";

  if (hasBackendSession() && String(id).startsWith("LOP_")) {
    try {
      const res = await apiClient.patch(`/v1/payroll/lop/${encodeURIComponent(id)}`, { status: "Approved" });
      const serverRow = res?.data || {};
      const updatedRecord = normalizeAndRecalcRecord({
        ...records[index],
        ...serverRow,
        status: "Approved",
        approvedBy: approverName,
        approvedAt: serverRow.approvedAt || new Date().toISOString(),
      });
      records[index] = updatedRecord;
      saveLopRecords([...records]);
      return { ok: true, record: updatedRecord };
    } catch (err) {
      reportSaveError('Loss of pay record')(err);
      return { ok: false, error: err?.data?.message || err?.message || "Failed to approve LOP record." };
    }
  }

  const updatedRecord = normalizeAndRecalcRecord({
    ...records[index],
    status: "Approved",
    approvedBy: approverName,
    approvedAt: new Date().toISOString()
  });

  records[index] = updatedRecord;
  saveLopRecords([...records]);
  return { ok: true, record: updatedRecord };
}

/**
 * Reject a pending LOP record with comments
 */
export async function rejectLopRecord(id, rejectionReason, currentUser) {
  if (!rejectionReason || !rejectionReason.trim()) {
    return { ok: false, error: "Rejection reason / comments are mandatory." };
  }

  const records = loadLopRecords();
  const index = records.findIndex((r) => r.id === id);
  if (index === -1) {
    return { ok: false, error: "LOP record not found." };
  }

  const rejecterName = currentUser?.name
    ? `${currentUser.name} (${currentUser.role || currentUser.systemRole || 'HR'})`
    : "HR Administrator";

  if (hasBackendSession() && String(id).startsWith("LOP_")) {
    try {
      await apiClient.patch(`/v1/payroll/lop/${encodeURIComponent(id)}`, {
        status: "Rejected",
        comment: rejectionReason.trim(),
      });
    } catch (err) {
      reportSaveError('Loss of pay record')(err);
      return { ok: false, error: err?.data?.message || err?.message || "Failed to reject LOP record." };
    }
  }

  const updatedRecord = {
    ...records[index],
    status: "Rejected",
    rejectionReason: rejectionReason.trim(),
    rejectedBy: rejecterName,
    rejectedAt: new Date().toISOString()
  };

  records[index] = updatedRecord;
  saveLopRecords([...records]);
  return { ok: true, record: updatedRecord };
}

/**
 * Cancel an LOP record
 */
export async function cancelLopRecord(id, currentUser) {
  const records = loadLopRecords();
  const index = records.findIndex((r) => r.id === id);
  if (index === -1) {
    return { ok: false, error: "LOP record not found." };
  }

  if (hasBackendSession() && String(id).startsWith("LOP_")) {
    try {
      await apiClient.patch(`/v1/payroll/lop/${encodeURIComponent(id)}`, { status: "Cancelled" });
    } catch (err) {
      reportSaveError('Loss of pay record')(err);
      return { ok: false, error: err?.data?.message || err?.message || "Failed to cancel LOP record." };
    }
  }

  const cancellerName = currentUser?.name || "HR Admin";
  const updatedRecord = {
    ...records[index],
    status: "Cancelled",
    cancelledBy: cancellerName,
    cancelledAt: new Date().toISOString()
  };

  records[index] = updatedRecord;
  saveLopRecords([...records]);
  return { ok: true, record: updatedRecord };
}

/**
 * Mark LOP records as processed when payroll is executed
 */
export function markLopAsProcessed(ids = []) {
  if (!ids || ids.length === 0) return;
  const records = loadLopRecords();
  const idSet = new Set(ids);
  const now = new Date().toISOString();

  const updated = records.map((r) => {
    if (idSet.has(r.id) && r.status === "Approved") {
      return { ...r, status: "Processed in Payroll", processedAt: now };
    }
    return r;
  });

  saveLopRecords(updated);
}

/**
 * Query approved LOP deduction for a given employee in a specific payCycle
 * Reused by Payroll & Payslip generation
 */
export function getApprovedLopForEmployee(employeeId, payCycle = currentPayMonth()) {
  if (!employeeId) return { totalLopDays: 0, totalLopDeduction: 0, records: [] };

  const records = loadLopRecords();
  const target = String(employeeId).trim().toLowerCase();
  const empRecords = records.filter((r) =>
    String(r.employeeId || "").trim().toLowerCase() === target &&
    ((r.payrollMonth || "").toLowerCase() === String(payCycle || "").toLowerCase() || payCycle === "All") &&
    (r.status === "Approved" || r.status === "Processed in Payroll")
  );

  const totalLopDays = empRecords.reduce((acc, r) => acc + (Number(r.lopDays) || 0), 0);
  const totalLopDeduction = empRecords.reduce((acc, r) => acc + (Number(r.totalDeduction) || 0), 0);

  return {
    totalLopDays: Number(totalLopDays.toFixed(1)),
    totalLopDeduction: Math.round(totalLopDeduction),
    records: empRecords
  };
}

/**
 * Export LOP records to standard CSV string
 */
export function exportLopToCSV(records) {
  const headers = [
    "LOP ID",
    "Employee ID",
    "Employee Name",
    "Department",
    "Designation",
    "From Date",
    "To Date",
    "LOP Type",
    "LOP Days",
    "Daily Rate (INR)",
    "Total Deduction (INR)",
    "Reason",
    "Payroll Month",
    "Status",
    "Created By",
    "Created At",
    "Approved/Rejected By",
    "Remarks / Notes"
  ];

  const escapeCsv = (val) => {
    const str = String(val ?? "");
    if (str.includes(",") || str.includes('"') || str.includes("\n")) {
      return `"${str.replace(/"/g, '""')}"`;
    }
    return str;
  };

  const rows = records.map((r) => [
    escapeCsv(r.id),
    escapeCsv(r.employeeId),
    escapeCsv(r.employeeName),
    escapeCsv(r.department),
    escapeCsv(r.designation),
    escapeCsv(r.fromDate),
    escapeCsv(r.toDate),
    escapeCsv(r.lopType),
    escapeCsv(r.lopDays),
    escapeCsv(r.dailyRate),
    escapeCsv(r.totalDeduction),
    escapeCsv(r.reason),
    escapeCsv(r.payrollMonth),
    escapeCsv(r.status),
    escapeCsv(r.createdBy),
    escapeCsv(r.createdAt ? r.createdAt.substring(0, 10) : ""),
    escapeCsv(r.approvedBy || r.rejectedBy || ""),
    escapeCsv(r.remarks || r.rejectionReason || "")
  ].join(","));

  return [headers.join(","), ...rows].join("\n");
}
