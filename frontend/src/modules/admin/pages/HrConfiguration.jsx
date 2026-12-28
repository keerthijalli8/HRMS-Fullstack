import { useCallback, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { CalendarCheck, CalendarDays, Check, Clock3, Edit3, History, Plus, Save, Settings2, SlidersHorizontal, Trash2, UserPlus, X } from "lucide-react";
import { apiClient, hasBackendSession } from "../../../api/index.js";
import { useAuth } from "../../../auth/AuthContext.jsx";
import { readAdminProfile } from "../services/adminProfile";
import { DEFAULT_ATTENDANCE_SETTINGS, readAttendanceSettings, saveAttendanceSettings } from "../services/attendanceSettings";
import useLocalStorage from "../hooks/use_localstorage";
import { MetricCard, PageHeader, SectionCard } from "../components/ModulePrimitives";
import CompanyHolidayCalendar from "../../../components/CompanyHolidayCalendar.jsx";
import { useLiveData } from "../../../hooks/useLiveData.js";
import "../style/HrConfiguration.css";

const CONFIG_KEY = "hrms-hr-configuration";
const LEAVE_KEY = "hrms-leave-policies";
const tabs = [["attendance", "Attendance Configuration"], ["shifts", "Shift Configuration"], ["leave", "Leave Configuration"], ["holidays", "Holiday Configuration"]];
const defaultShifts = [
  { id: "shift-general", name: "General Shift", code: "GEN", description: "Standard office shift (09:00 AM - 06:00 PM)", start: "09:00", end: "18:00", break: 60, hours: 8, grace: 15, offDays: "Saturday, Sunday", type: "General", status: "Active", assignedEmployees: 0, assignedDepartments: "All departments" },
  { id: "shift-b", name: "B Shift", code: "BSH", description: "Afternoon shift (02:00 PM - 11:00 PM)", start: "14:00", end: "23:00", break: 60, hours: 8, grace: 15, offDays: "Saturday, Sunday", type: "B Shift", status: "Active", assignedEmployees: 0, assignedDepartments: "Operations" },
  { id: "shift-c", name: "C Shift", code: "CSH", description: "Overnight shift (10:00 PM - 07:00 AM next day)", start: "22:00", end: "07:00", break: 60, hours: 8, grace: 15, offDays: "Saturday, Sunday", type: "C Shift", status: "Active", assignedEmployees: 0, assignedDepartments: "Operations" },
];

function formatShiftTime12h(hhmm) {
  const parts = String(hhmm || "").split(":");
  if (parts.length < 2) return hhmm || "--";
  const h = Number(parts[0]);
  const m = Number(parts[1]);
  if (Number.isNaN(h) || Number.isNaN(m)) return hhmm;
  const period = h >= 12 ? "PM" : "AM";
  const hour12 = h % 12 === 0 ? 12 : h % 12;
  return `${String(hour12).padStart(2, "0")}:${String(m).padStart(2, "0")} ${period}`;
}

function isOvernightShift(start, end) {
  return Boolean(start && end && end <= start);
}

function calculateShiftDurationHours(start, end, breakMinutes = 0) {
  const parse = (val) => {
    const [h, m] = String(val || "").split(":").map(Number);
    return Number.isNaN(h) || Number.isNaN(m) ? null : h * 60 + m;
  };
  const s = parse(start);
  const e = parse(end);
  if (s === null || e === null) return 8;
  const span = e <= s ? e + 24 * 60 - s : e - s;
  return Math.round((Math.max(span - Number(breakMinutes || 0), 0) / 60) * 10) / 10;
}
// Days per year are the same figures the server uses until a policy is saved here.
const leaveNames = [["Casual Leave", "CL", 12], ["Sick Leave", "SL", 10], ["Earned Leave", "EL", 15], ["Comp-off", "CO", 2], ["Maternity Leave", "ML", 182], ["Paternity Leave", "PTL", 15], ["Unpaid Leave (LOP)", "LWP", 0]];
export const defaultLeaves = leaveNames.map(([name, code, annual]) => ({ id: `leave-${code}`, name, code, annual, accrual: code === "LWP" ? 0 : Math.round((annual / 12) * 10) / 10, service: 0, consecutive: code === "ML" ? 182 : 10, notice: 1, paid: code !== "LWP", carryForward: code === "EL", maxCarryForward: code === "EL" ? 30 : 0, encashment: code === "EL", halfDay: true, negative: false, categories: "All employees", effectiveDate: "2026-01-01", status: "Active" }));
// Policies carry this version once they control balances. Lists saved before that are replaced by the figures in force.
const POLICY_VERSION = 2;
export const currentPolicies = (rows) => (rows.some((row) => row.version >= POLICY_VERSION) ? rows : [...defaultLeaves, ...rows.filter((row) => !/casual|sick|earned|paid|comp|maternity|paternity/i.test(row.name || ""))]);

const defaultAttendance = { ...DEFAULT_ATTENDANCE_SETTINGS, dailyHours: "8", weeklyDays: "Monday - Friday", offDays: "Saturday, Sunday", breakDuration: "60", calculationMethod: "Scheduled shift", gracePeriod: "15", lateThreshold: DEFAULT_ATTENDANCE_SETTINGS.lateAfter, lateCalculation: "After threshold", maxLate: "3", halfDayRule: "4 late arrivals", earlyThreshold: "15", earlyCalculation: "Minutes after threshold", earlyApproval: "Required", overtimeEligibility: "Eligible after scheduled hours", overtimeMinimum: "30", overtimeCalculation: "1.5x hourly rate", overtimeApproval: "Required", overtimeMaximum: "4", missingIn: "Mark absent and request regularization", missingOut: "Mark incomplete", regularization: "Allowed within 7 days", correctionApproval: "Manager then HR", locationBased: "Optional", lockingPeriod: "3 days" };
// Entries saved by earlier versions stored "[object Object]" instead of the values.
const historyText = (value) => (!value || value === "[object Object]" ? "—" : value);
const defaultConfig = { attendance: defaultAttendance, permissions: { view: true, attendance: true, shifts: true, leave: true, holidays: true, history: true }, updatedAt: "", updatedBy: "" };
const fieldLabels = { start: "Office Start Time", end: "Office End Time", dailyHours: "Daily Working Hours", weeklyDays: "Weekly Working Days", offDays: "Weekly Off Days", breakDuration: "Break Duration (minutes)", calculationMethod: "Attendance Calculation Method", gracePeriod: "Grace Period (minutes)", lateThreshold: "Late Arrival Threshold", lateCalculation: "Late Mark Calculation", maxLate: "Maximum Allowed Late Arrivals", halfDayRule: "Half-Day Conversion Rules", earlyThreshold: "Early Check-Out Threshold (minutes)", earlyCalculation: "Early Departure Calculation", earlyApproval: "Approval Requirement", overtimeEligibility: "Overtime Eligibility", overtimeMinimum: "Minimum Overtime Duration (minutes)", overtimeCalculation: "Overtime Calculation Method", overtimeApproval: "Overtime Approval Requirement", overtimeMaximum: "Maximum Overtime Hours", missingIn: "Missing Punch-In Rules", missingOut: "Missing Punch-Out Rules", regularization: "Attendance Regularization", correctionApproval: "Attendance Correction Approval", locationBased: "Location-Based Attendance", lockingPeriod: "Attendance Locking Period" };
const sections = { general: ["General Attendance Settings", ["start", "end", "dailyHours", "weeklyDays", "offDays", "breakDuration", "calculationMethod"]], late: ["Late Arrival Rules", ["gracePeriod", "lateThreshold", "lateCalculation", "maxLate", "halfDayRule"]], early: ["Early Departure Rules", ["earlyThreshold", "earlyCalculation", "earlyApproval"]], overtime: ["Overtime Rules", ["overtimeEligibility", "overtimeMinimum", "overtimeCalculation", "overtimeApproval", "overtimeMaximum"]], management: ["Attendance Management Rules", ["missingIn", "missingOut", "regularization", "correctionApproval", "locationBased", "lockingPeriod"]] };

const adminName = () => readAdminProfile()?.name || "Organization Admin";
const prettyDate = (value) => value ? new Date(value).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "Not configured";
const EMPTY_DATA = { shifts: [], assignments: [], employees: [], holidays: [] };
export const toShiftRow = (s) => ({
  id: s.id,
  name: s.name,
  code: s.code,
  description: s.description || "",
  start: s.startTime,
  end: s.endTime,
  isOvernight: Boolean(s.isOvernight ?? isOvernightShift(s.startTime, s.endTime)),
  break: s.breakMinutes ?? 60,
  hours: s.durationHours ?? calculateShiftDurationHours(s.startTime, s.endTime, s.breakMinutes ?? 60),
  grace: s.graceMinutes ?? 15,
  offDays: s.weeklyOffs || "Saturday, Sunday",
  type: s.shiftType || "Custom",
  workMode: s.workMode || "Office",
  status: s.isActive ? "Active" : "Inactive",
  assignedDepartments: "All departments",
});
async function loadConfiguration() {
  const [shifts, assignments, employees, holidays] = await Promise.all([
    apiClient.get("/v1/shifts?includeInactive=true"),
    apiClient.get("/v1/shifts/assignments"),
    apiClient.get("/v1/employees?includeInactive=true"),
    apiClient.get("/v1/holidays"),
  ]);
  return { shifts: (shifts.data || []).map(toShiftRow), assignments: assignments.data || [], employees: employees.data || [], holidays: holidays.data || [] };
}

export default function HrConfiguration() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const tab = tabs.some(([key]) => key === params.get("tab")) ? params.get("tab") : "attendance";
  const setTab = (key) => setParams({ tab: key });
  const [config, setConfig] = useLocalStorage(CONFIG_KEY, defaultConfig);
  const { data: serverData, error: loadError, reload } = useLiveData(loadConfiguration, ["shifts", "employees", "holidays"], EMPTY_DATA);
  const [demoShifts, setDemoShifts] = useState(defaultShifts);
  const backend = hasBackendSession();
  const shifts = backend ? serverData.shifts : demoShifts;
  const { assignments: shiftAssignments, employees: shiftEmployees, holidays } = serverData;
  const [savedLeaves, setSavedLeaves] = useLocalStorage(LEAVE_KEY, defaultLeaves);
  const leaves = useMemo(() => currentPolicies(savedLeaves), [savedLeaves]);
  // Every row is stamped together, because the server reads the list as a whole.
  const setLeaves = useCallback((update) => setSavedLeaves((current) => {
    const rows = currentPolicies(current);
    return (typeof update === "function" ? update(rows) : update).map((row) => ({ ...row, version: POLICY_VERSION }));
  }), [setSavedLeaves]);
  const [attendance, setAttendance] = useState(() => ({ ...defaultAttendance, ...readAttendanceSettings(), ...(config.attendance || {}) }));
  const [editingShift, setEditingShift] = useState(null);
  const [editingLeave, setEditingLeave] = useState(null);
  const [notice, setNotice] = useState("");
  const authRole = String(user?.role || "").trim().toUpperCase();
  const canEdit =
    !authRole ||
    ["ADMIN", "HR_ADMIN", "HR", "ADMINISTRATION", "ORGANIZATION ADMIN"].includes(authRole) ||
    /admin|hr/i.test(`${readAdminProfile()?.designation || ""} ${readAdminProfile()?.department || ""}`);
  const year = new Date().getFullYear();
  const activeLeaves = leaves.filter((item) => item.status === "Active").length;
  const yearHolidays = holidays.filter((item) => String(item.date || "").startsWith(String(year)) && item.status !== "Inactive").length;
  const history = config.history || [];
  const updateAttendance = (key, value) => setAttendance((current) => ({ ...current, [key]: value }));
  const commit = (name, previous, next, updater) => {
    const now = new Date().toISOString();
    updater();
    setConfig((current) => ({ ...current, updatedAt: now, updatedBy: adminName(), history: [{ name, previous: String(previous ?? ""), next: String(next ?? ""), updatedBy: adminName(), updatedAt: now }, ...(current.history || [])].slice(0, 100) }));
    setNotice(`${name} saved.`);
    window.setTimeout(() => setNotice(""), 2800);
  };
  const saveAttendance = () => {
    try {
      const next = saveAttendanceSettings({ ...attendance, start: attendance.start, end: attendance.end, lateAfter: attendance.lateThreshold, workingDays: attendance.weeklyDays });
      const changed = Object.keys(next).filter((key) => String(next[key]) !== String(config.attendance?.[key] ?? ""));
      const listed = (values) => changed.map((key) => `${fieldLabels[key] || key}: ${values?.[key] || "not set"}`).join(", ");
      commit("Attendance rules", listed(config.attendance), listed(next), () => setConfig((current) => ({ ...current, attendance: { ...attendance, ...next } })));
    } catch (error) { setNotice(error.message); }
  };
  const summary = useMemo(() => [{ label: "Attendance Rules Configured", value: Object.values(attendance).filter(Boolean).length, filter: "attendance", icon: Settings2 }, { label: "Active Shifts", value: shifts.filter((item) => item.status === "Active").length, filter: "shifts", icon: Clock3 }, { label: "Active Leave Types", value: activeLeaves, filter: "leave", icon: CalendarDays }, { label: `Total Holidays ${year}`, value: yearHolidays, filter: "holidays", icon: CalendarDays }], [attendance, shifts, activeLeaves, yearHolidays, year]);
  return <div className="hr-config-page"><PageHeader eyebrow="HRMS / ADMINISTRATION" title="HR Configuration" description="Centralize attendance rules, employee shifts, leave policies and holiday calendars used by your existing HR modules." action={<span className={`hr-config-access ${canEdit ? "allowed" : "restricted"}`}>{canEdit ? "Authorized administrator" : "View only"}</span>} />
    <SectionCard title="HR Configuration submodules" description="Open the employee-facing HR modules connected to these configuration settings."><div className="hr-submodule-grid"><button type="button" className="hr-submodule-card" onClick={() => navigate("/admin/attendance")}><span className="hr-submodule-icon"><CalendarCheck size={20} /></span><span><strong>Attendance</strong><small>View attendance records, status and holiday schedules.</small></span><span className="hr-submodule-link">Open page</span></button><button type="button" className="hr-submodule-card" onClick={() => navigate("/admin/leaves")}><span className="hr-submodule-icon"><CalendarDays size={20} /></span><span><strong>Leave Management</strong><small>Review leave applications, balances and approvals.</small></span><span className="hr-submodule-link">Open page</span></button></div></SectionCard>
    <div className="hr-config-summary">{summary.map((item) => <MetricCard key={item.label} {...item} onClick={() => navigate(`/admin/hr-configuration/records?filter=${item.filter}`)} detail="View records" />)}</div>
    <div className="hr-config-meta"><span><strong>Last updated:</strong> {prettyDate(config.updatedAt)}</span><span><strong>Updated by:</strong> {config.updatedBy || "Not configured"}</span></div>
    {loadError && <div className="module-notice" role="alert">{loadError}</div>}
    {notice && <div className="module-notice"><Check size={16} />{notice}</div>}
    <nav className="hr-config-tabs" aria-label="HR configuration sections">{tabs.map(([key, label]) => <button type="button" key={key} className={tab === key ? "active" : ""} onClick={() => setTab(key)}>{label}</button>)}</nav>
    {!canEdit && <div className="hr-config-readonly">You have view access only. Contact an Organization Admin or HR Admin to edit configuration.</div>}
    {tab === "attendance" && <AttendanceForm value={attendance} update={updateAttendance} save={saveAttendance} disabled={!canEdit} />}
    {tab === "shifts" && <ShiftConfig shifts={shifts} setDemoShifts={setDemoShifts} reload={reload} employees={shiftEmployees} assignments={shiftAssignments} editing={editingShift} setEditing={setEditingShift} disabled={!canEdit} commit={commit} />}
    {tab === "leave" && <LeaveConfig leaves={leaves} setLeaves={setLeaves} editing={editingLeave} setEditing={setEditingLeave} disabled={!canEdit} commit={commit} />}
    {tab === "holidays" && <CompanyHolidayCalendar />}
    <SectionCard title="Configuration history" description="New effective settings are recorded without changing historical attendance or leave records." className="hr-config-history"><div className="hr-history-list">{history.length ? history.map((item, index) => <div className="hr-history-row" key={`${item.updatedAt}-${index}`}><History size={16} /><div><strong>{item.name}</strong><span>{historyText(item.previous)} → {historyText(item.next)}</span></div><small>{item.updatedBy} · {prettyDate(item.updatedAt)}</small></div>) : <p className="module-empty">No configuration changes recorded yet.</p>}</div></SectionCard>
    <Permissions config={config} setConfig={setConfig} disabled={!canEdit} />
  </div>;
}

function AttendanceForm({ value, update, save, disabled }) { return <SectionCard title="Attendance rules" description="These settings are stored in the existing attendance settings used by Attendance and Dashboard." action={<div className="hr-form-actions"><button type="button" className="module-button secondary" onClick={() => window.location.reload()}>Cancel</button><button type="button" className="module-button" disabled={disabled} onClick={save}><Save size={15} />Save rules</button></div>}>{Object.entries(sections).map(([key, [title, fields]]) => <div className="hr-config-subsection" key={key}><h3>{title}</h3><div className="hr-field-grid">{fields.map((field) => <label key={field}>{fieldLabels[field]}<input disabled={disabled} type={field === "start" || field === "end" || field === "lateThreshold" ? "time" : "text"} value={value[field] || ""} onChange={(event) => update(field, event.target.value)} /></label>)}</div></div>)}</SectionCard>; }

function ShiftConfig({ shifts, setDemoShifts, reload, employees = [], assignments = [], editing, setEditing, disabled, commit }) {
  const [query, setQuery] = useState("");
  const [draft, setDraft] = useState(null);
  const [assignDraft, setAssignDraft] = useState(null);
  const [saving, setSaving] = useState(false);
  const [shiftError, setShiftError] = useState("");

  const visible = shifts.filter((item) => Object.values(item).join(" ").toLowerCase().includes(query.toLowerCase()));
  const open = (item = { id: "", name: "", code: "", description: "", start: "09:00", end: "18:00", break: 60, hours: 8, grace: 15, offDays: "Saturday, Sunday", type: "Custom", workMode: "Office", status: "Active", assignedEmployees: 0, assignedDepartments: "All departments" }) => {
    setShiftError("");
    setDraft({ ...item });
    setEditing(item.id || "new");
  };

  const assignmentCountByShift = useMemo(() => {
    const map = {};
    for (const a of assignments) {
      if (!a?.shiftId) continue;
      map[a.shiftId] = (map[a.shiftId] || 0) + 1;
    }
    return map;
  }, [assignments]);

  const save = async (event) => {
    event.preventDefault();
    setShiftError("");
    const cleanName = String(draft.name || "").trim();
    const cleanCode = String(draft.code || cleanName.slice(0, 4)).trim().toUpperCase();
    const duplicate = shifts.find(
      (s) =>
        s.id !== draft.id &&
        (String(s.name || "").trim().toLowerCase() === cleanName.toLowerCase() ||
          String(s.code || "").trim().toUpperCase() === cleanCode)
    );
    if (duplicate) {
      setShiftError(`Shift "${duplicate.name}" (${duplicate.code}) already exists.`);
      return;
    }
    await run(async () => {
      if (hasBackendSession()) {
        const payload = {
          name: cleanName,
          startTime: draft.start,
          endTime: draft.end,
          graceMinutes: Number(draft.grace),
          breakMinutes: Number(draft.break),
          weeklyOffs: draft.offDays || "Saturday, Sunday",
          description: draft.description || "",
          shiftType: draft.type || "Custom",
          workMode: draft.workMode || "Office",
        };
        if (draft.id) await apiClient.patch(`/v1/shifts/${encodeURIComponent(draft.id)}`, { ...payload, isActive: draft.status === "Active" ? 1 : 0 });
        else await apiClient.post("/v1/shifts", { ...payload, code: cleanCode });
      } else {
        const item = { ...draft, id: draft.id || `shift-${Date.now()}`, name: cleanName, code: cleanCode, hours: calculateShiftDurationHours(draft.start, draft.end, draft.break) };
        setDemoShifts((current) => draft.id ? current.map((row) => row.id === item.id ? item : row) : [...current, item]);
      }
      commit("Shift policy", editing === "new" ? "None" : editing, cleanName, () => {});
      setDraft(null);
      setEditing(null);
    }, "Unable to save shift.");
  };

  /** Runs one change, shows what the server refused, and always reloads the list from the server. */
  const run = async (change, failure) => {
    setSaving(true);
    setShiftError("");
    try {
      await change();
      await reload();
    } catch (err) {
      setShiftError(err?.message || failure);
    } finally {
      setSaving(false);
    }
  };

  const toggleShiftStatus = (item) => run(async () => {
    const active = item.status !== "Active";
    if (hasBackendSession()) await apiClient.patch(`/v1/shifts/${encodeURIComponent(item.id)}`, { isActive: active ? 1 : 0 });
    else setDemoShifts((current) => current.map((row) => row.id === item.id ? { ...row, status: active ? "Active" : "Inactive" } : row));
  }, "Unable to change the shift.");

  const removeShift = async (item) => {
    if (!window.confirm(`Delete shift "${item.name}"?`)) return;
    await run(async () => {
      if (hasBackendSession()) await apiClient.delete(`/v1/shifts/${encodeURIComponent(item.id)}`);
      else setDemoShifts((current) => current.filter((row) => row.id !== item.id));
      commit("Shift policy", item.name, "Deleted", () => {});
    }, "Unable to delete the shift.");
  };

  const submitAssignment = async (event) => {
    event.preventDefault();
    if (!assignDraft?.shiftId || !assignDraft?.employeeId) return;
    await run(async () => {
      if (hasBackendSession()) await apiClient.post("/v1/shifts/assignments", { employeeId: assignDraft.employeeId, shiftId: assignDraft.shiftId });
      commit("Shift assignment", "Unassigned", `${assignDraft.employeeId} -> ${assignDraft.shiftName}`, () => {});
      setAssignDraft(null);
    }, "Unable to assign the shift.");
  };

  return (
    <SectionCard
      title="Employee shifts"
      description="Configure General Shift, B Shift, C Shift (overnight), or custom shifts and assign them to employees."
      action={
        <div className="hr-toolbar" style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <input className="module-input" style={{ maxWidth: 200 }} placeholder="Search shifts..." value={query} onChange={(e) => setQuery(e.target.value)} />
          <button className="module-button" disabled={disabled} onClick={() => open()}>
            <Plus size={15} />Create shift
          </button>
        </div>
      }
    >
      {shiftError && <p className="module-empty" style={{ color: "#b91c1c", textAlign: "left", padding: "6px 0" }} role="alert">{shiftError}</p>}
      {draft && (
        <form className="hr-editor-card" onSubmit={save}>
          <div className="hr-editor-heading">
            <h3>{editing === "new" ? "Create new shift" : "Edit shift"}</h3>
            <button type="button" onClick={() => setDraft(null)}><X size={16} /></button>
          </div>
          <div className="hr-field-grid">
            {[["name", "Shift Name"], ["code", "Shift Code"], ["description", "Description"], ["start", "Start Time"], ["end", "End Time"], ["break", "Break Duration (minutes)"], ["grace", "Grace Period (minutes)"], ["offDays", "Weekly Off Days"]].map(([key, label]) => (
              <label key={key}>
                {label}
                <input required={key === "name" || key === "code"} type={key === "start" || key === "end" ? "time" : key === "break" || key === "grace" ? "number" : "text"} value={draft[key] ?? ""} onChange={(event) => setDraft({ ...draft, [key]: event.target.value })} />
              </label>
            ))}
            <label>
              Shift Type
              <select value={draft.type} onChange={(event) => setDraft({ ...draft, type: event.target.value })}>
                {["General", "B Shift", "C Shift", "Morning", "Evening", "Night", "Custom"].map((item) => <option key={item}>{item}</option>)}
              </select>
            </label>
            <label>
              Status
              <select value={draft.status} onChange={(event) => setDraft({ ...draft, status: event.target.value })}>
                <option>Active</option>
                <option>Inactive</option>
              </select>
            </label>
          </div>
          {isOvernightShift(draft.start, draft.end) && (
            <p style={{ margin: "8px 0 0", fontSize: 12, color: "#0f766e", fontWeight: 600 }}>
              Overnight shift detected: ends on the next day ({formatShiftTime12h(draft.start)} – {formatShiftTime12h(draft.end)} +1 day, {calculateShiftDurationHours(draft.start, draft.end, draft.break)}h net).
            </p>
          )}
          <div className="hr-form-actions">
            <button type="button" className="module-button secondary" onClick={() => setDraft(null)}>Cancel</button>
            <button className="module-button" disabled={saving}><Save size={15} />{saving ? "Saving..." : "Save shift"}</button>
          </div>
        </form>
      )}
      {assignDraft && (
        <form className="hr-editor-card" onSubmit={submitAssignment} style={{ marginBottom: 12 }}>
          <div className="hr-editor-heading">
            <h3>Assign {assignDraft.shiftName}</h3>
            <button type="button" onClick={() => setAssignDraft(null)}><X size={16} /></button>
          </div>
          <div className="hr-field-grid">
            <label>
              Select Employee
              <select required value={assignDraft.employeeId} onChange={(e) => setAssignDraft({ ...assignDraft, employeeId: e.target.value })}>
                <option value="">Choose employee...</option>
                {employees.map((emp) => (
                  <option key={emp.id} value={emp.id}>{emp.name} ({emp.id}) — {emp.department}</option>
                ))}
              </select>
            </label>
          </div>
          <div className="hr-form-actions">
            <button type="button" className="module-button secondary" onClick={() => setAssignDraft(null)}>Cancel</button>
            <button className="module-button" disabled={saving}><Save size={15} />Assign Shift</button>
          </div>
        </form>
      )}
      <div className="hr-table-wrap">
        <table className="module-table">
          <thead>
            <tr><th>Shift</th><th>Schedule</th><th>Type</th><th>Grace / Break</th><th>Assigned</th><th>Status</th><th>Actions</th></tr>
          </thead>
          <tbody>
            {visible.map((item) => {
              const overnight = Boolean(item.isOvernight ?? isOvernightShift(item.start, item.end));
              const assignedCount = assignmentCountByShift[item.id] ?? item.assignedEmployees ?? 0;
              return (
              <tr key={item.id}>
                <td><strong>{item.name}</strong><small>{item.code}{item.description ? ` · ${item.description}` : ""}</small></td>
                <td>
                  {formatShiftTime12h(item.start)} – {formatShiftTime12h(item.end)}
                  {overnight ? " (Next day)" : ""}
                  <small>{item.offDays}{overnight ? " · Overnight" : ""}</small>
                </td>
                <td>{item.type}</td>
                <td>{item.grace}m grace · {item.break}m break</td>
                <td>{assignedCount}</td>
                <td><span className={`module-status ${item.status === "Active" ? "success" : "muted"}`}>{item.status}</span></td>
                <td>
                  <div style={{ display: "flex", gap: 4 }}>
                    <button className="module-icon-button" disabled={disabled} onClick={() => setAssignDraft({ shiftId: item.id, shiftName: item.name, employeeId: "" })} title="Assign to employee"><UserPlus size={15} /></button>
                    <button className="module-icon-button" disabled={disabled} onClick={() => open(item)} title="Edit shift"><Edit3 size={15} /></button>
                    <button className="module-icon-button" disabled={disabled} onClick={() => toggleShiftStatus(item)} title="Activate or deactivate"><SlidersHorizontal size={15} /></button>
                    <button className="module-icon-button danger" disabled={disabled} onClick={() => removeShift(item)} title="Delete shift"><Trash2 size={15} /></button>
                  </div>
                </td>
              </tr>
              );
            })}
          </tbody>
        </table>
        {!visible.length && <p className="module-empty">No shifts match your search.</p>}
      </div>
    </SectionCard>
  );
}

function LeaveConfig({ leaves, setLeaves, editing, setEditing, disabled, commit }) { const [query, setQuery] = useState(""); const [draft, setDraft] = useState(null); const visible = leaves.filter((item) => Object.values(item).join(" ").toLowerCase().includes(query.toLowerCase())); const open = (item = { id: "", name: "", code: "", annual: 12, accrual: 1, service: 0, consecutive: 10, notice: 1, paid: true, carryForward: false, maxCarryForward: 0, encashment: false, halfDay: true, negative: false, categories: "All employees", effectiveDate: new Date().toISOString().slice(0, 10), status: "Active" }) => { setDraft({ ...item }); setEditing(item.id || "new"); }; const save = (event) => { event.preventDefault(); setLeaves((current) => draft.id ? current.map((item) => item.id === draft.id ? draft : item) : [...current, { ...draft, id: `leave-${Date.now()}` }]); commit("Leave policy", editing === "new" ? "None" : editing, draft.name, () => {}); setDraft(null); setEditing(null); }; return <SectionCard title="Leave policies" description="Configure the policies consumed by leave applications and balances." action={<div className="hr-toolbar"><button className="module-button" disabled={disabled} onClick={() => open()}><Plus size={15} />Create leave type</button></div>}>{draft && <form className="hr-editor-card" onSubmit={save}><div className="hr-editor-heading"><h3>{editing === "new" ? "Create leave policy" : "Edit leave policy"}</h3><button type="button" onClick={() => setDraft(null)}><X size={16} /></button></div><div className="hr-field-grid">{[["name", "Leave Name"], ["code", "Leave Code"], ["annual", "Annual Leave Allocation"], ["accrual", "Monthly Accrual"], ["service", "Minimum Service Eligibility (months)"], ["consecutive", "Maximum Consecutive Days"], ["notice", "Minimum Notice Period (days)"], ["categories", "Applicable Employee Categories"], ["effectiveDate", "Policy Effective Date"]].map(([key, label]) => <label key={key}>{label}<input required={key === "name"} type={key === "effectiveDate" ? "date" : "text"} value={draft[key] ?? ""} onChange={(event) => setDraft({ ...draft, [key]: event.target.value })} /></label>)}{[["paid", "Paid Leave"], ["carryForward", "Carry Forward"], ["encashment", "Leave Encashment"], ["halfDay", "Half-Day Leave"], ["negative", "Negative Balance"]].map(([key, label]) => <label className="hr-check-field" key={key}><input type="checkbox" checked={Boolean(draft[key])} onChange={(event) => setDraft({ ...draft, [key]: event.target.checked })} />{label}</label>)}<label>Status<select value={draft.status} onChange={(event) => setDraft({ ...draft, status: event.target.value })}><option>Active</option><option>Inactive</option></select></label></div><div className="hr-form-actions"><button type="button" className="module-button secondary" onClick={() => setDraft(null)}>Cancel</button><button className="module-button"><Save size={15} />Save policy</button></div></form>}<div className="hr-table-wrap"><table className="module-table"><thead><tr><th>Leave type</th><th>Allocation</th><th>Rules</th><th>Paid</th><th>Status</th><th>Actions</th></tr></thead><tbody>{visible.map((item) => <tr key={item.id}><td><strong>{item.name}</strong><small>{item.code} · Effective {item.effectiveDate}</small></td><td>{item.annual} / year<br />{item.accrual} / month</td><td>{item.notice} days notice · {item.consecutive} max consecutive<br />{item.categories}</td><td>{item.paid ? "Yes" : "No"}</td><td><span className={`module-status ${item.status === "Active" ? "success" : "muted"}`}>{item.status}</span></td><td><button className="module-icon-button" disabled={disabled} onClick={() => open(item)} title="Edit leave policy"><Edit3 size={15} /></button><button className="module-icon-button" disabled={disabled} onClick={() => setLeaves((current) => current.map((row) => row.id === item.id ? { ...row, status: row.status === "Active" ? "Inactive" : "Active" } : row))} title="Activate or deactivate"><SlidersHorizontal size={15} /></button></td></tr>)}</tbody></table></div></SectionCard>; }

function Permissions({ config, setConfig, disabled }) { const labels = [["view", "View HR Configuration"], ["attendance", "Edit Attendance Rules"], ["shifts", "Manage Shifts"], ["leave", "Manage Leave Policies"], ["holidays", "Manage Holidays"], ["history", "View Configuration History"]]; return <SectionCard title="HR Configuration permissions" description="These controls mirror the permissions that should be granted from the existing Permissions page."><div className="hr-permission-grid">{labels.map(([key, label]) => <label key={key}><input type="checkbox" disabled={disabled} checked={Boolean(config.permissions?.[key])} onChange={(event) => setConfig((current) => ({ ...current, permissions: { ...current.permissions, [key]: event.target.checked } }))} /><span>{label}</span></label>)}</div></SectionCard>; }
