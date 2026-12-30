import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Building2,
  Calendar,
  CheckCircle2,
  ChevronRight,
  Clock,
  History as HistoryIcon,
  Layers,
  LayoutGrid,
  RefreshCw,
  X,
  XCircle,
} from 'lucide-react';
import {
  getDepartmentPayrollDetails,
  getDepartmentPayrollSummary,
  getManagerTeamSalaryStructures,
  managerReviewPayrollRun,
} from '../../../shared/payroll/payrollApi.js';
import { subscribeLiveSync } from '../../../services/liveSync.js';

const money = (value) =>
  new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 2,
  }).format(Number(value) || 0);

const STATUS_BADGE = {
  Pending: 'bg-amber-50 text-amber-800 border-amber-200',
  'Pending Approval': 'bg-amber-50 text-amber-800 border-amber-200',
  'Pending Payment': 'bg-amber-50 text-amber-800 border-amber-200',
  'Manager Approved': 'bg-sky-50 text-sky-700 border-sky-200',
  Approved: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  Locked: 'bg-indigo-50 text-indigo-700 border-indigo-200',
  Paid: 'bg-teal-50 text-teal-800 border-teal-200',
  'Partially Paid': 'bg-sky-50 text-sky-700 border-sky-200',
  'Not Payable': 'bg-red-50 text-red-700 border-red-200',
  Rejected: 'bg-red-50 text-red-700 border-red-200',
  Draft: 'bg-slate-100 text-slate-700 border-slate-200',
  Calculated: 'bg-sky-50 text-sky-700 border-sky-200',
};

const TABS = [
  { id: 'overview', label: 'Overview', icon: LayoutGrid },
  { id: 'processing', label: 'Processing', icon: Clock },
  { id: 'structures', label: 'Salary Structure', icon: Layers },
  { id: 'history', label: 'History', icon: HistoryIcon },
];

function StatusBadge({ status }) {
  const cls = STATUS_BADGE[status] || 'bg-slate-100 text-slate-700 border-slate-200';
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold whitespace-nowrap ${cls}`}>
      {status || 'Pending'}
    </span>
  );
}

/**
 * Manager Payroll Dashboard — 4 Tabs: Overview, Processing, Salary Structure, History.
 * Strictly department-wise in default views; employee-level details appear ONLY inside
 * the authorized Department Payroll Details drill-down. Zero HR editing controls.
 */
export default function ManagerPayrollDashboard({ onTriggerToast }) {
  const [activeTab, setActiveTab] = useState('overview');
  const [data, setData] = useState(null);
  const [selectedPeriod, setSelectedPeriod] = useState('');
  const [historyStatusFilter, setHistoryStatusFilter] = useState('ALL');
  const [historyPeriodFilter, setHistoryPeriodFilter] = useState('ALL');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  // Approve / Reject modal
  const [reviewModal, setReviewModal] = useState(null); // { run, action }
  const [comment, setComment] = useState('');

  // Department drill-down drawer/modal
  const [drilldown, setDrilldown] = useState(null); // API detail payload
  const [drillLoading, setDrillLoading] = useState(false);

  // Manager-scoped team salary structures (strictly reporting employees from backend)
  const [teamStructures, setTeamStructures] = useState([]);
  const [teamStructMeta, setTeamStructMeta] = useState({ message: '', hierarchyMissing: false });
  const [teamStructLoading, setTeamStructLoading] = useState(false);

  const loadData = useCallback(
    async ({ silent = false, period = selectedPeriod } = {}) => {
      if (!silent) setLoading(true);
      setError('');
      try {
        const res = await getDepartmentPayrollSummary(
          period ? { payPeriod: period } : {}
        );
        setData(res || null);
        if (!period && res?.selectedPeriod) {
          setSelectedPeriod(res.selectedPeriod);
        }
      } catch (err) {
        setError(err?.message || 'Failed to load department payroll data.');
      } finally {
        setLoading(false);
      }
    },
    [selectedPeriod]
  );

  const loadTeamStructures = useCallback(async () => {
    setTeamStructLoading(true);
    try {
      const res = await getManagerTeamSalaryStructures();
      setTeamStructures(Array.isArray(res?.data) ? res.data : []);
      setTeamStructMeta({
        message: res?.message || '',
        hierarchyMissing: Boolean(res?.hierarchyMissing),
      });
    } catch (err) {
      setTeamStructures([]);
      setTeamStructMeta({
        message: err?.message || 'Unable to load team salary structures.',
        hierarchyMissing: false,
      });
    } finally {
      setTeamStructLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
    loadTeamStructures();
    return subscribeLiveSync(['payroll'], () => {
      loadData({ silent: true });
      loadTeamStructures();
    });
  }, [loadData, loadTeamStructures]);

  const handlePeriodChange = (nextPeriod) => {
    setSelectedPeriod(nextPeriod);
    loadData({ period: nextPeriod });
  };

  const openDepartmentDetails = async (runId, department) => {
    if (!runId || !department) return;
    setDrillLoading(true);
    setError('');
    try {
      const res = await getDepartmentPayrollDetails(runId, department);
      setDrilldown(res?.data || null);
    } catch (err) {
      setError(err?.message || 'Unable to load department payroll details.');
    } finally {
      setDrillLoading(false);
    }
  };

  const openReviewModal = (run, action) => {
    setComment('');
    setReviewModal({ run, action });
  };

  const handleSubmitReview = async () => {
    if (!reviewModal?.run?.runId) return;
    const isReject = reviewModal.action === 'reject';
    if (isReject && comment.trim().length < 3) {
      setError('A rejection reason/comment of at least 3 characters is required.');
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      await managerReviewPayrollRun(
        reviewModal.run.runId,
        reviewModal.action,
        comment.trim()
      );
      onTriggerToast?.(
        isReject
          ? `Payroll request for ${reviewModal.run.payPeriod} rejected.`
          : `Payroll request for ${reviewModal.run.payPeriod} approved and forwarded to Admin.`,
        isReject ? 'warning' : 'success'
      );
      setReviewModal(null);
      setComment('');
      await loadData({ silent: false });
    } catch (err) {
      setError(err?.message || 'Unable to submit payroll review.');
    } finally {
      setSubmitting(false);
    }
  };

  const pendingRequests = Array.isArray(data?.pendingRequests) ? data.pendingRequests : [];
  const departmentRows = Array.isArray(data?.departmentRows) ? data.departmentRows : [];
  const deptSalaryStructures = Array.isArray(data?.departmentSalaryStructures)
    ? data.departmentSalaryStructures
    : [];
  const history = Array.isArray(data?.history) ? data.history : [];
  const availablePeriods = Array.isArray(data?.availablePeriods) ? data.availablePeriods : [];

  const filteredHistoryRows = useMemo(() => {
    const out = [];
    for (const h of history) {
      if (historyPeriodFilter !== 'ALL' && h.payPeriod !== historyPeriodFilter) continue;
      if (historyStatusFilter !== 'ALL' && h.status !== historyStatusFilter && h.paymentStatus !== historyStatusFilter) {
        continue;
      }
      if (Array.isArray(h.departments) && h.departments.length > 0) {
        for (const d of h.departments) {
          out.push({
            ...d,
            runId: h.runId,
            approvalStatus: h.status,
            paymentDate: d.paymentDate || h.paymentDate,
          });
        }
      } else {
        out.push({
          runId: h.runId,
          department: 'Organization Total',
          payPeriod: h.payPeriod,
          grossPayroll: h.totalGross,
          totalDeductions: h.totalDeductions,
          netPayroll: h.totalNet,
          paidAmount: h.paidAmount ?? 0,
          remainingAmount: h.remainingAmount ?? h.totalNet,
          paymentStatus: h.paymentStatus || 'Pending Payment',
          paymentDate: h.paymentDate,
          approvalStatus: h.status,
        });
      }
    }
    return out;
  }, [history, historyPeriodFilter, historyStatusFilter]);

  return (
    <div className="w-full min-w-0 flex flex-col gap-5 font-sans text-ink">
      {/* Header & Tabs */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3 w-full min-w-0">
        <div className="hr-tab-track inline-flex flex-wrap items-center gap-1 rounded-xl p-1 w-fit max-w-full bg-surface2 border border-line/60">
          {TABS.map((t) => {
            const TabIcon = t.icon;
            const active = activeTab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setActiveTab(t.id)}
                aria-pressed={active}
                className={`inline-flex items-center gap-2 h-8 px-3.5 rounded-lg text-xs font-semibold transition whitespace-nowrap cursor-pointer ${
                  active
                    ? 'bg-surface text-accent shadow-sm'
                    : 'text-muted hover:text-ink'
                }`}
              >
                <TabIcon size={14} />
                {t.label}
                {t.id === 'processing' && pendingRequests.length > 0 && (
                  <span className="ml-0.5 inline-flex items-center justify-center rounded-full bg-amber-100 text-amber-800 px-1.5 py-0.2 text-[10px] font-bold">
                    {pendingRequests.length}
                  </span>
                )}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {availablePeriods.length > 0 && (activeTab === 'overview' || activeTab === 'history') && (
            <select
              value={activeTab === 'history' ? historyPeriodFilter : selectedPeriod}
              onChange={(e) =>
                activeTab === 'history'
                  ? setHistoryPeriodFilter(e.target.value)
                  : handlePeriodChange(e.target.value)
              }
              aria-label="Payroll period"
              className="h-9 rounded-xl border border-line bg-surface px-3 text-xs font-medium text-ink focus:outline-none focus:border-accent cursor-pointer"
            >
              {activeTab === 'history' && <option value="ALL">All Months</option>}
              {availablePeriods.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          )}
          <button
            type="button"
            onClick={() => loadData()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-xl border border-line bg-surface text-xs font-semibold text-ink hover:text-accent disabled:opacity-50 cursor-pointer"
          >
            <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700">
          {error}
        </div>
      )}

      {/* ======================================================
          TAB 1 — OVERVIEW (Department-wise cards, click to drill down)
      ====================================================== */}
      {activeTab === 'overview' && (
        <section className="flex flex-col gap-4">
          <div className="rounded-2xl border border-line bg-surface p-5 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-bold text-ink">
                  Department-Wise Payroll Overview {selectedPeriod ? `— ${selectedPeriod}` : ''}
                </h2>
                <p className="text-xs text-muted mt-0.5">
                  Click any department card to view its reconciled payroll details.
                </p>
              </div>
              {data?.financialYear && (
                <span className="text-[11px] font-semibold text-muted bg-surface2 border border-line rounded-full px-3 py-1">
                  {data.financialYear}
                </span>
              )}
            </div>
          </div>

          {loading ? (
            <div className="rounded-2xl border border-line bg-surface p-10 text-center text-xs text-muted">
              Loading department payroll overview...
            </div>
          ) : departmentRows.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-line bg-surface p-10 text-center text-xs text-muted">
              No department payroll records available for the selected period.
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
              {departmentRows.map((dept) => (
                <button
                  key={`${dept.runId}-${dept.department}`}
                  type="button"
                  onClick={() => openDepartmentDetails(dept.runId, dept.department)}
                  className="text-left rounded-2xl border border-line bg-surface p-5 shadow-sm hover:border-accent/60 hover:shadow-md transition flex flex-col gap-4 cursor-pointer"
                >
                  <div className="flex items-start justify-between gap-3 w-full">
                    <div className="flex items-center gap-3 min-w-0">
                      <div className="h-10 w-10 rounded-xl bg-accent/10 text-accent flex items-center justify-center shrink-0">
                        <Building2 size={18} />
                      </div>
                      <div className="min-w-0">
                        <h3 className="text-sm font-bold text-ink truncate">{dept.department}</h3>
                        <p className="text-[11px] text-muted flex items-center gap-1 mt-0.5">
                          <Calendar size={11} />
                          {dept.payPeriod}
                        </p>
                      </div>
                    </div>
                    <StatusBadge status={dept.paymentStatus} />
                  </div>

                  <div className="grid grid-cols-3 gap-2 border-t border-line/50 pt-3 w-full">
                    <div>
                      <div className="text-[10px] uppercase tracking-wider text-muted font-semibold">Gross</div>
                      <div className="text-xs font-bold text-ink mt-0.5">{money(dept.grossPayroll)}</div>
                    </div>
                    <div>
                      <div className="text-[10px] uppercase tracking-wider text-muted font-semibold">Deductions</div>
                      <div className="text-xs font-bold text-bad mt-0.5">{money(dept.totalDeductions)}</div>
                    </div>
                    <div>
                      <div className="text-[10px] uppercase tracking-wider text-muted font-semibold">Net</div>
                      <div className="text-xs font-bold text-good mt-0.5">{money(dept.netPayroll)}</div>
                    </div>
                  </div>

                  <div className="flex items-center justify-between text-[11px] font-semibold text-accent w-full">
                    <span>Approval: {dept.approvalStatus}</span>
                    <span className="inline-flex items-center gap-0.5">
                      View Details <ChevronRight size={13} />
                    </span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      {/* ======================================================
          TAB 2 — PROCESSING (HR Payroll Approval Requests ONLY)
      ====================================================== */}
      {activeTab === 'processing' && (
        <section className="rounded-2xl border border-line bg-surface shadow-sm overflow-hidden">
          <div className="px-5 py-4 border-b border-line/60 flex items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-bold text-ink">HR Payroll Approval Requests</h2>
              <p className="text-xs text-muted mt-0.5">
                Only payroll runs submitted by HR and awaiting Manager approval appear here. Draft and Calculated runs are excluded.
              </p>
            </div>
            <StatusBadge status={`${pendingRequests.length} Pending Approval`} />
          </div>

          {pendingRequests.length === 0 ? (
            <div className="px-5 py-12 text-center text-xs text-muted">
              No payroll approval requests available.
            </div>
          ) : (
            <div className="divide-y divide-line/60">
              {pendingRequests.map((req) => (
                <div key={req.runId} className="p-5 flex flex-col gap-4">
                  <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
                    <div className="flex flex-wrap items-center gap-2.5">
                      <span className="font-mono text-xs font-bold text-accent">{req.runId}</span>
                      <span className="inline-flex items-center gap-1 text-sm font-bold text-ink">
                        <Calendar size={14} className="text-muted" />
                        {req.payPeriod}
                      </span>
                      <StatusBadge status="Pending Approval" />
                      {req.submittedAt && (
                        <span className="text-[11px] text-muted">
                          Submitted: {new Date(req.submittedAt).toLocaleString('en-IN')}
                        </span>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2 shrink-0">
                      {(req.departments || []).length > 0 && (
                        <button
                          type="button"
                          onClick={() => openDepartmentDetails(req.runId, req.departments[0].department)}
                          className="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-xl border border-line bg-surface2 text-xs font-semibold text-ink hover:text-accent cursor-pointer"
                        >
                          View Details
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={submitting}
                        onClick={() => openReviewModal(req, 'reject')}
                        className="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-xl border border-red-200 bg-red-50 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:opacity-50 cursor-pointer"
                      >
                        <XCircle size={14} />
                        Reject
                      </button>
                      <button
                        type="button"
                        disabled={submitting}
                        onClick={() => openReviewModal(req, 'approve')}
                        className="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-xl bg-accent text-on-accent text-xs font-semibold shadow-sm hover:brightness-105 disabled:opacity-50 cursor-pointer"
                      >
                        <CheckCircle2 size={14} />
                        Approve
                      </button>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <div className="rounded-xl border border-line bg-surface2/60 p-3">
                      <div className="text-[11px] text-muted font-medium">Total Gross</div>
                      <div className="text-sm font-bold text-ink mt-0.5">{money(req.totalGross)}</div>
                    </div>
                    <div className="rounded-xl border border-line bg-surface2/60 p-3">
                      <div className="text-[11px] text-muted font-medium">Total Deductions</div>
                      <div className="text-sm font-bold text-bad mt-0.5">{money(req.totalDeductions)}</div>
                    </div>
                    <div className="rounded-xl border border-line bg-surface2/60 p-3">
                      <div className="text-[11px] text-muted font-medium">Total Net Payroll</div>
                      <div className="text-sm font-bold text-good mt-0.5">{money(req.totalNet)}</div>
                    </div>
                  </div>

                  <div className="overflow-x-auto rounded-xl border border-line/70">
                    <table className="w-full min-w-[660px] text-left text-xs">
                      <thead className="bg-surface2 text-muted uppercase text-[10.5px] font-semibold tracking-wider">
                        <tr>
                          <th className="px-4 py-2.5">Department</th>
                          <th className="px-4 py-2.5 text-right">Gross Payroll</th>
                          <th className="px-4 py-2.5 text-right">Total Deductions</th>
                          <th className="px-4 py-2.5 text-right">Net Payroll</th>
                          <th className="px-4 py-2.5">Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line/40">
                        {(req.departments || []).map((d) => (
                          <tr key={`${req.runId}-${d.department}`}>
                            <td className="px-4 py-2.5 font-semibold text-ink">{d.department}</td>
                            <td className="px-4 py-2.5 text-right font-num">{money(d.grossPayroll)}</td>
                            <td className="px-4 py-2.5 text-right font-num text-bad">{money(d.totalDeductions)}</td>
                            <td className="px-4 py-2.5 text-right font-num font-bold text-good">{money(d.netPayroll)}</td>
                            <td className="px-4 py-2.5"><StatusBadge status="Pending Approval" /></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* ======================================================
          TAB 3 — SALARY STRUCTURE (Strictly Manager-scoped direct reports, read-only)
      ====================================================== */}
      {activeTab === 'structures' && (
        <section className="rounded-2xl border border-line bg-surface shadow-sm overflow-hidden">
          <div className="px-5 py-4 border-b border-line/60">
            <h2 className="text-sm font-bold text-ink">My Team Salary Structures</h2>
            <p className="text-xs text-muted mt-0.5">
              Read-only view strictly limited to employees reporting to you. Editing and company-wide salary structures are restricted to HR.
            </p>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-[11px]">
              <thead className="bg-surface2 text-muted uppercase text-[10px] font-semibold tracking-wide">
                <tr>
                  <th className="px-2.5 py-2.5 whitespace-nowrap">Employee</th>
                  <th className="px-2.5 py-2.5 whitespace-nowrap">Emp ID</th>
                  <th className="px-2.5 py-2.5 whitespace-nowrap">Department</th>
                  <th className="px-2.5 py-2.5 whitespace-nowrap">Designation</th>
                  <th className="px-2.5 py-2.5 text-right whitespace-nowrap">Basic</th>
                  <th className="px-2.5 py-2.5 text-right whitespace-nowrap">Gross</th>
                  <th className="px-2.5 py-2.5 text-right whitespace-nowrap">Deductions</th>
                  <th className="px-2.5 py-2.5 text-right whitespace-nowrap">Net</th>
                  <th className="px-2.5 py-2.5 whitespace-nowrap">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line/40">
                {teamStructLoading ? (
                  <tr>
                    <td colSpan={9} className="px-4 py-8 text-center text-muted">
                      Loading your team&apos;s salary structures...
                    </td>
                  </tr>
                ) : teamStructures.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="px-4 py-10 text-center text-muted">
                      {teamStructMeta.message ||
                        'No active salary structures found for employees reporting to you.'}
                    </td>
                  </tr>
                ) : (
                  teamStructures.map((s) => (
                    <tr key={s.employeeId} className="hover:bg-surface2/50">
                      <td className="px-2.5 py-2.5 font-semibold text-ink whitespace-nowrap">{s.employeeName}</td>
                      <td className="px-2.5 py-2.5 font-mono text-accent whitespace-nowrap">{s.employeeId}</td>
                      <td className="px-2.5 py-2.5 text-muted whitespace-nowrap">{s.department || '—'}</td>
                      <td className="px-2.5 py-2.5 text-muted whitespace-nowrap">{s.designation || '—'}</td>
                      <td className="px-2.5 py-2.5 text-right font-num whitespace-nowrap">{money(s.monthlyBasic)}</td>
                      <td className="px-2.5 py-2.5 text-right font-num font-semibold whitespace-nowrap">{money(s.monthlyGross)}</td>
                      <td className="px-2.5 py-2.5 text-right font-num text-bad whitespace-nowrap">{money(s.deductions)}</td>
                      <td className="px-2.5 py-2.5 text-right font-num font-bold text-good whitespace-nowrap">{money(s.monthlyNet)}</td>
                      <td className="px-2.5 py-2.5 whitespace-nowrap"><StatusBadge status={s.status} /></td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* ======================================================
          TAB 4 — HISTORY (Department-wise Monthly History with Paid/Remaining)
      ====================================================== */}
      {activeTab === 'history' && (
        <section className="rounded-2xl border border-line bg-surface shadow-sm overflow-hidden">
          <div className="px-5 py-4 border-b border-line/60 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-bold text-ink">Monthly Payroll History</h2>
              <p className="text-xs text-muted mt-0.5">
                Historical department-wise records. Paid amount reflects actual payment/deposit records only (Approved ≠ Paid). Click a row for details.
              </p>
            </div>
            <select
              value={historyStatusFilter}
              onChange={(e) => setHistoryStatusFilter(e.target.value)}
              aria-label="Filter history status"
              className="h-9 rounded-xl border border-line bg-surface2 px-3 text-xs text-ink cursor-pointer"
            >
              <option value="ALL">All Statuses</option>
              <option value="Pending">Pending</option>
              <option value="Manager Approved">Manager Approved</option>
              <option value="Approved">Approved</option>
              <option value="Locked">Locked</option>
              <option value="Paid">Paid</option>
              <option value="Pending Payment">Pending Payment</option>
              <option value="Rejected">Rejected</option>
            </select>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] text-left text-xs">
              <thead className="bg-surface2 text-muted uppercase text-[10px] font-semibold tracking-wider">
                <tr>
                  <th className="px-3 py-2.5 whitespace-nowrap">Payroll Month</th>
                  <th className="px-3 py-2.5 whitespace-nowrap">Department</th>
                  <th className="px-3 py-2.5 text-right whitespace-nowrap">Gross</th>
                  <th className="px-3 py-2.5 text-right whitespace-nowrap">Deductions</th>
                  <th className="px-3 py-2.5 text-right whitespace-nowrap">Net</th>
                  <th className="px-3 py-2.5 text-right whitespace-nowrap">Paid</th>
                  <th className="px-3 py-2.5 text-right whitespace-nowrap">Remaining</th>
                  <th className="px-3 py-2.5 whitespace-nowrap">Payment</th>
                  <th className="px-3 py-2.5 whitespace-nowrap">Approval</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line/40">
                {filteredHistoryRows.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="px-4 py-8 text-center text-muted">
                      No monthly payroll history matches the selected filters.
                    </td>
                  </tr>
                ) : (
                  filteredHistoryRows.map((row, idx) => (
                    <tr
                      key={`${row.runId}-${row.department}-${idx}`}
                      onClick={() => openDepartmentDetails(row.runId, row.department)}
                      className="hover:bg-surface2/60 cursor-pointer"
                    >
                      <td className="px-3 py-2.5 font-medium text-ink whitespace-nowrap">{row.payPeriod}</td>
                      <td className="px-3 py-2.5 font-semibold text-accent whitespace-nowrap">{row.department}</td>
                      <td className="px-3 py-2.5 text-right font-num whitespace-nowrap">{money(row.grossPayroll)}</td>
                      <td className="px-3 py-2.5 text-right font-num text-bad whitespace-nowrap">{money(row.totalDeductions)}</td>
                      <td className="px-3 py-2.5 text-right font-num font-bold text-ink whitespace-nowrap">{money(row.netPayroll)}</td>
                      <td className="px-3 py-2.5 text-right font-num font-semibold text-good whitespace-nowrap">{money(row.paidAmount)}</td>
                      <td className="px-3 py-2.5 text-right font-num text-amber-700 whitespace-nowrap">{money(row.remainingAmount)}</td>
                      <td className="px-3 py-2.5 whitespace-nowrap"><StatusBadge status={row.paymentStatus} /></td>
                      <td className="px-3 py-2.5 whitespace-nowrap"><StatusBadge status={row.approvalStatus} /></td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Department Payroll Details Drill-Down Modal */}
      {(drillLoading || drilldown) && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4">
          <div className="w-full max-w-4xl max-h-[88vh] flex flex-col rounded-2xl border border-line bg-surface shadow-2xl overflow-hidden">
            <div className="px-5 py-4 border-b border-line flex items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-ink">
                  {drillLoading
                    ? 'Loading Department Payroll Details...'
                    : `${drilldown.department} — ${drilldown.payPeriod}`}
                </h3>
                {!drillLoading && drilldown && (
                  <div className="flex flex-wrap items-center gap-2 mt-1">
                    <StatusBadge status={drilldown.approvalStatus} />
                    <StatusBadge status={drilldown.paymentStatus} />
                    {drilldown.paymentDate && (
                      <span className="text-[11px] text-muted">
                        Paid: {new Date(drilldown.paymentDate).toLocaleDateString('en-IN')}
                      </span>
                    )}
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={() => setDrilldown(null)}
                aria-label="Close department details"
                className="h-8 w-8 rounded-lg border border-line bg-surface2 flex items-center justify-center text-ink hover:text-accent cursor-pointer"
              >
                <X size={16} />
              </button>
            </div>

            {drillLoading ? (
              <div className="p-10 text-center text-xs text-muted">Loading...</div>
            ) : (
              drilldown && (
                <div className="p-5 overflow-y-auto flex flex-col gap-4">
                  <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                    <div className="rounded-xl border border-line bg-surface2/60 p-3">
                      <div className="text-[10px] uppercase text-muted font-semibold">Gross</div>
                      <div className="text-sm font-bold text-ink mt-0.5">{money(drilldown.totals?.grossPayroll)}</div>
                    </div>
                    <div className="rounded-xl border border-line bg-surface2/60 p-3">
                      <div className="text-[10px] uppercase text-muted font-semibold">Deductions</div>
                      <div className="text-sm font-bold text-bad mt-0.5">{money(drilldown.totals?.totalDeductions)}</div>
                    </div>
                    <div className="rounded-xl border border-line bg-surface2/60 p-3">
                      <div className="text-[10px] uppercase text-muted font-semibold">Net</div>
                      <div className="text-sm font-bold text-ink mt-0.5">{money(drilldown.totals?.netPayroll)}</div>
                    </div>
                    <div className="rounded-xl border border-line bg-surface2/60 p-3">
                      <div className="text-[10px] uppercase text-muted font-semibold">Paid</div>
                      <div className="text-sm font-bold text-good mt-0.5">{money(drilldown.totals?.paidAmount)}</div>
                    </div>
                    <div className="rounded-xl border border-line bg-surface2/60 p-3">
                      <div className="text-[10px] uppercase text-muted font-semibold">Remaining</div>
                      <div className="text-sm font-bold text-amber-700 mt-0.5">{money(drilldown.totals?.remainingAmount)}</div>
                    </div>
                  </div>

                  <div className="overflow-x-auto rounded-xl border border-line">
                    <table className="w-full min-w-[680px] text-left text-xs">
                      <thead className="bg-surface2 text-muted uppercase text-[10.5px] font-semibold tracking-wider">
                        <tr>
                          <th className="px-3.5 py-2.5">Employee ID</th>
                          <th className="px-3.5 py-2.5">Employee Name</th>
                          <th className="px-3.5 py-2.5">Designation</th>
                          <th className="px-3.5 py-2.5 text-right">Gross</th>
                          <th className="px-3.5 py-2.5 text-right">Deductions</th>
                          <th className="px-3.5 py-2.5 text-right">Net</th>
                          <th className="px-3.5 py-2.5">Payment Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line/40">
                        {(drilldown.employees || []).length === 0 ? (
                          <tr>
                            <td colSpan={7} className="px-4 py-8 text-center text-muted">
                              No individual payroll items recorded for this department.
                            </td>
                          </tr>
                        ) : (
                          drilldown.employees.map((emp) => (
                            <tr key={emp.employeeId}>
                              <td className="px-3.5 py-2.5 font-mono text-accent">{emp.employeeId}</td>
                              <td className="px-3.5 py-2.5 font-semibold text-ink">{emp.employeeName}</td>
                              <td className="px-3.5 py-2.5 text-muted">{emp.designation || '—'}</td>
                              <td className="px-3.5 py-2.5 text-right font-num">{money(emp.grossSalary)}</td>
                              <td className="px-3.5 py-2.5 text-right font-num text-bad">{money(emp.totalDeductions)}</td>
                              <td className="px-3.5 py-2.5 text-right font-num font-bold text-good">{money(emp.netSalary)}</td>
                              <td className="px-3.5 py-2.5"><StatusBadge status={emp.paymentStatus} /></td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              )
            )}
          </div>
        </div>
      )}

      {/* Approve / Reject Modal */}
      {reviewModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4">
          <div className="w-full max-w-md rounded-2xl border border-line bg-surface p-5 shadow-2xl">
            <h3 className="text-sm font-bold text-ink">
              {reviewModal.action === 'reject'
                ? `Reject Payroll Request — ${reviewModal.run.payPeriod}`
                : `Approve Payroll Request — ${reviewModal.run.payPeriod}`}
            </h3>
            <p className="text-xs text-muted mt-1">
              {reviewModal.action === 'reject'
                ? 'Please enter a mandatory rejection reason (minimum 3 characters).'
                : 'Approving records your Manager approval and forwards the run to Admin for final approval.'}
            </p>
            <textarea
              rows={3}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              placeholder={
                reviewModal.action === 'reject'
                  ? 'Enter rejection reason...'
                  : 'Optional approval comment...'
              }
              className="mt-3 w-full rounded-xl border border-line bg-surface2 p-3 text-xs text-ink focus:outline-none focus:border-accent"
            />
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setReviewModal(null)}
                className="h-9 px-3.5 rounded-xl border border-line bg-surface2 text-xs font-semibold text-ink cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={submitting || (reviewModal.action === 'reject' && comment.trim().length < 3)}
                onClick={handleSubmitReview}
                className={`h-9 px-4 rounded-xl text-xs font-semibold text-white disabled:opacity-50 cursor-pointer ${
                  reviewModal.action === 'reject' ? 'bg-red-600 hover:bg-red-700' : 'bg-accent hover:brightness-105'
                }`}
              >
                {submitting
                  ? 'Saving...'
                  : reviewModal.action === 'reject'
                  ? 'Confirm Rejection'
                  : 'Confirm Approval'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
