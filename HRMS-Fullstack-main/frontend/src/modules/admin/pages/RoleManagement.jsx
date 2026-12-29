import { Link } from "react-router-dom";
import { KeyRound } from "lucide-react";
import { apiClient } from "../../../api/index.js";
import { normalizePermissionState } from "../../../auth/permissions.js";
import { useLiveData } from "../../../hooks/useLiveData.js";
import { SectionCard } from "../components/ModulePrimitives";
import useEmployeeRecords from "../hooks/useEmployeeRecords";
import "../style/Modules.css";

// The roles the server recognises. Each one opens its own dashboard.
const ROLES = [
  ["ADMIN", "Organization Admin", "Admin dashboard, company settings, payroll approval and permissions"],
  ["HR", "HR Manager", "HR dashboard, employee records, leave, attendance and payroll preparation"],
  ["MANAGER", "Manager", "Manager dashboard and the people who report to them"],
  ["TEAM_LEAD", "Team Leader", "Team Lead dashboard and their own team"],
  ["IT_ADMIN", "IT Admin", "IT Admin dashboard, accounts, equipment and help tickets"],
  ["EMPLOYEE", "Employee", "Employee dashboard and their own records"],
];

const loadPermissions = async () => (await apiClient.get("/v1/permissions")).data || {};

export default function RoleManagement() {
  const employees = useEmployeeRecords();
  const { data: saved, error } = useLiveData(loadPermissions, ["permissions"], {});

  return (
    <div className="module-page">
      <SectionCard title="Roles" description="What each role is for, how many people have it, and how many modules it can open.">
        {error && <p className="module-notice" role="alert">{error}</p>}
        <div className="module-table-wrap">
          <table className="module-table">
            <thead><tr><th>Role</th><th>Purpose</th><th>People</th><th>Modules allowed</th><th>Actions</th></tr></thead>
            <tbody>
              {ROLES.map(([role, label, purpose]) => {
                const people = employees.filter((employee) => {
                  const value = String(employee.rawRole || "").toUpperCase();
                  return employee.status !== "Inactive" && (value === role || (role === "HR" && value === "HR_ADMIN"));
                }).length;
                const modules = Object.values(normalizePermissionState(saved[label.toUpperCase()] || saved[role], label).modules);
                return (
                  <tr key={role}>
                    <td><strong>{label}</strong></td>
                    <td>{purpose}</td>
                    <td>{people}</td>
                    <td>{modules.filter(Boolean).length} of {modules.length}</td>
                    <td>
                      <Link className="module-button secondary" to={`/admin/permissions?role=${encodeURIComponent(label)}`}><KeyRound size={14} /> Change access</Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p>To give someone a different role, edit the person under <Link to="/admin/employees">Employees</Link>.</p>
      </SectionCard>
    </div>
  );
}
