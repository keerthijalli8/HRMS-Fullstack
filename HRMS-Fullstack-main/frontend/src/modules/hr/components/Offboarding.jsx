import React, { useState, useEffect } from 'react';
import { apiClient } from '../../../api/index.js';
import { useLiveData } from '../../../hooks/useLiveData.js';
import { loadEmployees, subscribeEmployeesStore, syncEmployeesFromApi } from '../services/employeeStore.js';
import { Icon } from './Icon.jsx';

const CHECKLIST_ITEMS = [
  { key: "itAssets", label: "IT Assets & Laptop Return" },
  { key: "managerHandover", label: "Knowledge & Project Handover" },
  { key: "financeSettlement", label: "Finance & FnF Settlement" },
  { key: "exitInterview", label: "HR Exit Interview & NOC" }
];

const loadOffboarding = async () => (await apiClient.get('/v1/offboarding')).data || [];

const emptyForm = () => ({
  empId: '',
  resignationDate: new Date().toISOString().split('T')[0],
  lastWorkingDay: '',
  reason: 'Better Career Opportunity',
});

export function Offboarding({ onTriggerToast }) {
  const [activeTab, setActiveTab] = useState("active"); // 'active' (Resignation & Clearance) | 'records' (Exit Records)
  const { data: records, error, reload } = useLiveData(loadOffboarding, ['documents', 'employees']);

  const [exitFilter, setExitFilter] = useState("All");
  const [isModalOpen, setIsModalOpen] = useState(false);

  const [formData, setFormData] = useState(emptyForm);
  const [employees, setEmployees] = useState(loadEmployees);
  useEffect(() => {
    syncEmployeesFromApi();
    return subscribeEmployeesStore(setEmployees);
  }, []);

  const save = async (work, success) => {
    try {
      await work();
      await reload();
      if (success) onTriggerToast?.(success);
      return true;
    } catch (err) {
      onTriggerToast?.(err?.message || 'The change was not saved. Please try again.');
      return false;
    }
  };

  const update = (id, changes, success) =>
    save(() => apiClient.patch(`/v1/offboarding/${encodeURIComponent(id)}`, changes), success);

  // Submit New Resignation
  const handleAddResignation = async (e) => {
    e.preventDefault();
    const employee = employees.find((item) => item.id === formData.empId);
    if (!employee) return;

    const saved = await save(() => apiClient.post('/v1/offboarding', {
      employeeId: employee.id,
      employeeName: employee.name,
      roleTitle: employee.designation || 'Employee',
      department: employee.dept || '',
      resignationDate: formData.resignationDate,
      lastWorkingDay: formData.lastWorkingDay || formData.resignationDate,
      reason: formData.reason,
      checklist: Object.fromEntries(CHECKLIST_ITEMS.map((item) => [item.key, false])),
    }), `Resignation submitted for ${employee.name}`);
    if (!saved) return;
    setIsModalOpen(false);
    setFormData(emptyForm());
  };

  // Approve Resignation -> Move to Clearance
  const handleApproveResignation = (id) =>
    update(id, { clearanceStatus: 'Clearance Pending' }, 'Resignation approved. Clearance checklist initiated.');

  // Toggle Individual Checklist Item
  const handleToggleChecklist = (id, key) => {
    const record = records.find((rec) => rec.id === id);
    if (record) update(id, { checklist: { ...record.checklist, [key]: !record.checklist?.[key] } });
  };

  // Finalize Exit -> Move to Exit Records
  const handleCompleteExit = (rec) => {
    if (!CHECKLIST_ITEMS.every((item) => rec.checklist?.[item.key])) {
      onTriggerToast?.('Please complete all 4 clearance checklist items before finalizing exit.');
      return;
    }
    update(rec.id, { clearanceStatus: 'Completed' }, `Offboarding completed for ${rec.name}. Moved to Exit Records.`);
  };

  const activeOffboardings = records.filter(r => r.status !== "Completed");
  const completedExits = records.filter(r => r.status === "Completed");

  const filteredActive = activeOffboardings.filter(
    r => exitFilter === "All" || r.status === exitFilter
  );

  const filteredCompleted = completedExits;

  const summary = [
    {
      label: "Pending Approvals",
      count: records.filter(r => r.status === "Pending Approval").length,
      status: "Pending Approval",
      tab: "active"
    },
    {
      label: "Clearance Process",
      count: records.filter(r => r.status === "Clearance Pending").length,
      status: "Clearance Pending",
      tab: "active"
    },
    {
      label: "Completed Exits",
      count: completedExits.length,
      status: "All",
      tab: "records"
    }
  ];

  return (
    <div className="hr-admin-page flex flex-col gap-3 w-full min-w-0">
      {error && <p role="alert" className="text-xs text-bad">{error}</p>}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 w-full">
        {summary.map(item => (
          <button
            key={item.label}
            type="button"
            aria-pressed={
              activeTab === item.tab && exitFilter === item.status
            }
            onClick={() => {
              setActiveTab(item.tab);
              setExitFilter(item.status);
            }}
            className="glass-card hr-admin-kpi text-left"
          >
            <span className="text-xs font-semibold text-muted">
              {item.label}
            </span>

            <span className="text-2xl font-bold font-num text-ink">
              {item.count}
            </span>
          </button>
        ))}
      </div>

      <div className="hr-admin-toolbar">

        <div className="hr-admin-tabs flex flex-wrap bg-surface2 p-1 rounded-xl border border-line">

          <button
            type="button"
            onClick={() => {
              setActiveTab("active");
              setExitFilter("All");
            }}
            className={
              "px-3 py-2 rounded-lg text-xs font-semibold " +
              (activeTab === "active"
                ? "bg-accent text-on-accent"
                : "text-ink")
            }
          >
            Resignations & Clearance ({activeOffboardings.length})
          </button>

          <button
            type="button"
            onClick={() => {
              setActiveTab("records");
              setExitFilter("All");
            }}
            className={
              "px-3 py-2 rounded-lg text-xs font-semibold " +
              (activeTab === "records"
                ? "bg-accent text-on-accent"
                : "text-ink")
            }
          >
            Exit Records ({completedExits.length})
          </button>

        </div>

        <div className="flex flex-wrap items-center gap-2">

          {activeTab === "active" && (
            <select
              aria-label="Clearance status"
              value={exitFilter}
              onChange={e => setExitFilter(e.target.value)}
              className="rounded-lg px-3 py-2 text-xs"
            >
              <option value="All">All Active Records</option>
              <option value="Pending Approval">Pending Approval</option>
              <option value="Clearance Pending">Clearance Pending</option>
            </select>
          )}

          <button
            type="button"
            onClick={() => setIsModalOpen(true)}
            className="bg-accent text-on-accent px-3 py-2 rounded-lg text-xs font-semibold whitespace-nowrap"
          >
            + Submit Resignation
          </button>

        </div>
      </div>

      {/* TAB 1: RESIGNATIONS & CLEARANCE CHECKLIST */}
      {activeTab === "active" && (
        <div className="flex flex-col gap-3 w-full">
          {filteredActive.length > 0 ? (
            filteredActive.map(rec => {
              const clearedCount = Object.values(rec.checklist).filter(Boolean).length;
              const isAllCleared = clearedCount === 4;

              return (
                <div key={rec.id} className="glass-card !p-4 border border-line rounded-xl w-full">
                  {/* Top Employee & Resignation Info */}
                  <div>
                    <div className="flex justify-between items-start gap-2">
                      <div>
                        <h3 className="text-base font-bold text-ink">{rec.name}</h3>
                        <p className="text-xs text-muted">{rec.empId} • {rec.role} ({rec.department})</p>
                      </div>
                      <span className={`px-2.5 py-1 rounded-full text-[10px] font-semibold border ${
                        rec.status === "Pending Approval"
                          ? "bg-amber-500/15 text-warn border-amber-500/30"
                          : "bg-sky-500/15 text-accent border-sky-500/30"
                      }`}>
                        {rec.status}
                      </span>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mt-3 p-3 rounded-xl bg-surface2/50 border border-line/50 text-[11px]">
                      <div>
                        <span className="text-muted block">Resigned On</span>
                        <strong className="text-ink">{rec.resignationDate}</strong>
                      </div>
                      <div>
                        <span className="text-muted block">Last Working Day</span>
                        <strong className="text-ink">{rec.lastWorkingDay || "TBD"}</strong>
                      </div>
                      <div>
                        <span className="text-muted block">Reason</span>
                        <strong className="text-ink break-words block">{rec.reason}</strong>
                      </div>
                    </div>
                  </div>

                  {/* Clearance Checklist */}
                  <div className="space-y-2">
                    <div className="flex justify-between items-center text-[11px]">
                      <span className="font-semibold text-muted uppercase tracking-wider">Clearance Checklist</span>
                      <span className="font-bold text-accent">{clearedCount} / 4 Cleared</span>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      {CHECKLIST_ITEMS.map(item => {
                        const checked = rec.checklist[item.key];
                        return (
                          <label
                            key={item.key}
                            className={`flex items-center gap-2 p-2.5 rounded-xl border text-xs cursor-pointer transition ${
                              checked
                                ? "bg-emerald-500/10 border-emerald-500/30 text-good"
                                : "bg-surface2/40 border-line/60 text-muted hover:text-ink"
                            }`}
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              disabled={rec.status === "Pending Approval"}
                              onChange={() => handleToggleChecklist(rec.id, item.key)}
                              className="accent-emerald-400 cursor-pointer"
                            />
                            <span className="break-words">{item.label}</span>
                          </label>
                        );
                      })}
                    </div>
                  </div>

                  {/* Action Buttons */}
                  <div className="flex justify-end gap-2 pt-3 border-t border-line/50">
                    {rec.status === "Pending Approval" ? (
                      <button
                        type="button"
                        onClick={() => handleApproveResignation(rec.id)}
                        className="bg-amber-500/20 hover:bg-amber-500/30 text-warn border border-amber-500/40 px-4 py-2 rounded-xl text-xs font-semibold transition cursor-pointer"
                      >
                        Approve Resignation
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => handleCompleteExit(rec)}
                        className={`px-4 py-2 rounded-xl text-xs font-semibold transition cursor-pointer ${
                          isAllCleared
                            ? "bg-emerald-500 text-slate-950 shadow hover:brightness-105"
                            : "bg-surface2 text-muted border border-line hover:text-ink"
                        }`}
                      >
                        Complete Exit & Archive
                      </button>
                    )}
                  </div>
                </div>
              );
            })
          ) : (
            <div className="col-span-full glass-card p-10 border border-line/80 rounded-2xl text-center text-muted text-xs">
              No active resignation or clearance requests found.
            </div>
          )}
        </div>
      )}

      {/* TAB 2: COMPLETED EXIT RECORDS */}
      {activeTab === "records" && (
        <div className="glass-card !p-0 border border-line rounded-xl overflow-x-auto w-full">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-line/60 text-muted uppercase text-[10px] tracking-wider bg-surface2/40">
                <th className="p-4 font-semibold">Employee</th>
                <th className="p-4 font-semibold">Role & Department</th>
                <th className="p-4 font-semibold">Resignation & LWD</th>
                <th className="p-4 font-semibold">Exit Reason</th>
                <th className="p-4 font-semibold text-right">Exit Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line/40 text-xs">
              {filteredCompleted.length > 0 ? (
                filteredCompleted.map(rec => (
                  <tr key={rec.id} className="hover:bg-surface2/30 transition">
                    <td className="p-4">
                      <span className="font-semibold text-ink block">{rec.name}</span>
                      <span className="text-[11px] text-muted">{rec.empId} • {rec.id}</span>
                    </td>
                    <td className="p-4">
                      <span className="text-ink block">{rec.role}</span>
                      <span className="text-[11px] text-muted">{rec.department}</span>
                    </td>
                    <td className="p-4">
                      <span className="text-ink block">LWD: {rec.lastWorkingDay}</span>
                      <span className="text-[11px] text-muted">Resigned: {rec.resignationDate}</span>
                    </td>
                    <td className="p-4 text-ink/90">{rec.reason}</td>
                    <td className="p-4 text-right">
                      <span className="px-2.5 py-1 rounded-full text-[10px] font-semibold bg-emerald-500/15 text-good border border-emerald-500/30">
                        Relieved & Cleared
                      </span>
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan="5" className="p-8 text-center text-muted text-xs">
                    No completed exit records found.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* MODAL: SUBMIT RESIGNATION */}
      {isModalOpen && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm z-[9999] flex items-center justify-center p-4">
          <div className="glass-card hr-admin-modal border border-line rounded-2xl shadow-2xl w-full max-w-md overflow-hidden">
            <div className="bg-surface2/80 border-b border-line p-4 flex justify-between items-center">
              <h3 className="font-semibold text-sm text-ink font-display">Submit Employee Resignation</h3>
              <button type="button" onClick={() => setIsModalOpen(false)} className="text-muted hover:text-ink text-lg font-bold cursor-pointer">×</button>
            </div>
            <form onSubmit={handleAddResignation} className="p-5 space-y-3.5">
              <div>
                <label className="block text-[11px] font-semibold text-muted mb-1" htmlFor="exit-employee">Employee *</label>
                <select
                  id="exit-employee"
                  required
                  value={formData.empId}
                  onChange={(e) => setFormData({ ...formData, empId: e.target.value })}
                  className="w-full bg-surface2 border border-line rounded-xl px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                >
                  <option value="">Select employee</option>
                  {employees.map((item) => (
                    <option key={item.id} value={item.id}>{item.name} ({item.id}), {item.designation}</option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold text-muted mb-1">Resignation Date</label>
                  <input
                    type="date"
                    required
                    value={formData.resignationDate}
                    onChange={(e) => setFormData({ ...formData, resignationDate: e.target.value })}
                    className="w-full bg-surface2 border border-line rounded-xl px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-muted mb-1">Last Working Day *</label>
                  <input
                    type="date"
                    required
                    value={formData.lastWorkingDay}
                    onChange={(e) => setFormData({ ...formData, lastWorkingDay: e.target.value })}
                    className="w-full bg-surface2 border border-line rounded-xl px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                  />
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-semibold text-muted mb-1">Exit Reason</label>
                <select
                  value={formData.reason}
                  onChange={(e) => setFormData({ ...formData, reason: e.target.value })}
                  className="w-full bg-surface2 border border-line rounded-xl px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                >
                  <option value="Better Career Opportunity">Better Career Opportunity</option>
                  <option value="Higher Studies">Higher Studies</option>
                  <option value="Relocation">Relocation</option>
                  <option value="Personal / Health Reasons">Personal / Health Reasons</option>
                  <option value="Other">Other</option>
                </select>
              </div>

              <div className="flex justify-end gap-2 pt-3 border-t border-line">
                <button type="button" onClick={() => setIsModalOpen(false)} className="bg-surface2 text-ink px-4 py-2 rounded-xl text-xs font-semibold border border-line cursor-pointer">Cancel</button>
                <button type="submit" className="bg-accent text-on-accent px-4 py-2 rounded-xl text-xs font-semibold cursor-pointer">Submit Resignation</button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}