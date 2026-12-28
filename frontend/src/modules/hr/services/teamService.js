/**
 * Team & Employee Management Service Layer
 * Hierarchy calculation, department rollups, experience metrics,
 * and role-based data filtering.
 */

import { apiClient, hasBackendSession } from '../../../api/index.js';
import { employeeData as initialEmployees } from '../data/mockData.js';
import { SEEDED_DEPARTMENTS, formatExperience, getExperienceBand, formatTenureAtCompany } from '../config/teams.js';
import { getEffectiveDayRecords, getTodayDateKey } from './attendanceLog.js';
import { getMyAttendance } from './attendanceService.js';
import { syncEmployeesFromApi } from './employeeStore.js';
import { formatAddress, formatEmergencyContact, renderValue } from '../utils/renderValue.js';
import { logEvent, diffObjects } from './auditService.js';

const CURRENT_EMPLOYEE_DATA_VERSION = "3.0";
const DATA_VERSION_KEY = "hrms_employees_data_version";
const EMPLOYEES_STORAGE_KEY = "hrms_employees_v1";
const DEPARTMENTS_STORAGE_KEY = "hrms_custom_departments_v1";
const EVENT_NAME = "hrms_team_service_updated";

export async function syncTeamFromApi() {
  if (!hasBackendSession()) return;
  try {
    await syncEmployeesFromApi();
    localStorage.setItem(DATA_VERSION_KEY, CURRENT_EMPLOYEE_DATA_VERSION);
    const deptRes = await apiClient.get("/v1/departments").catch(() => null);
    if (Array.isArray(deptRes?.data)) {
      const mapped = deptRes.data.map((d) => ({
        id: d.id,
        name: d.name,
        code: d.code,
        headName: d.head_name || "",
        description: d.description,
        status: d.status || "Active",
        managerId: d.manager_id || "",
        icon: "briefcase",
      }));
      localStorage.setItem(DEPARTMENTS_STORAGE_KEY, JSON.stringify(mapped));
    }
    if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent(EVENT_NAME));
    }
  } catch (err) {
    console.warn("syncTeamFromApi failed:", err);
  }
}

const TEAM_ROLES = { MANAGER: "MAIN_TL", TEAM_LEAD: "TL" };

// The team pages place people by their access role and saved manager link.
function withTeamRole(employee) {
  const accessRole = String(employee.rawRole || "EMPLOYEE").toUpperCase();
  return { ...employee, role: TEAM_ROLES[accessRole] || "EMPLOYEE", accessRole };
}

// Helper: load stored employees (prefers PostgreSQL-synced store)
export function loadAllEmployees() {
  const backend = hasBackendSession();
  try {
    const raw = localStorage.getItem(EMPLOYEES_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed) && (parsed.length > 0 || backend) && parsed.every(e => e && (e.id || e.employeeId))) {
        return backend ? parsed.map(withTeamRole) : parsed;
      }
    }
  } catch (e) {
    console.warn("[teamService] Error loading stored employees:", e);
  }

  if (backend) {
    return [];
  }

  // Also check if employeeStore has registered employees
  try {
    const storeRaw = localStorage.getItem("hrms_employee_directory_v1");
    if (storeRaw) {
      const parsed = JSON.parse(storeRaw);
      if (Array.isArray(parsed) && parsed.length > 0 && parsed.every(e => e && (e.id || e.employeeId))) {
        return parsed;
      }
    }
  } catch (e) {}

  // Initialize with initialEmployees and stamp current version
  try {
    localStorage.setItem(EMPLOYEES_STORAGE_KEY, JSON.stringify(initialEmployees));
    localStorage.setItem(DATA_VERSION_KEY, CURRENT_EMPLOYEE_DATA_VERSION);
  } catch (e) {}
  return initialEmployees;
}

export function saveAllEmployees(list) {
  try {
    localStorage.setItem(EMPLOYEES_STORAGE_KEY, JSON.stringify(list));
    notifyTeamStoreUpdated();
    return true;
  } catch (e) {
    return false;
  }
}

export function loadDepartmentsList() {
  let custom = [];
  try {
    const raw = localStorage.getItem(DEPARTMENTS_STORAGE_KEY);
    if (raw) custom = JSON.parse(raw);
  } catch (e) {}

  if (hasBackendSession()) {
    return Array.isArray(custom) ? custom : [];
  }

  // Combine seeded + custom
  const combined = [...SEEDED_DEPARTMENTS];
  custom.forEach(c => {
    if (!combined.some(d => d.id === c.id || d.name.toLowerCase() === c.name.toLowerCase())) {
      combined.push(c);
    }
  });
  return combined;
}

export function saveDepartmentsList(list) {
  try {
    localStorage.setItem(DEPARTMENTS_STORAGE_KEY, JSON.stringify(list));
    notifyTeamStoreUpdated();
    return true;
  } catch (e) {
    return false;
  }
}

export function notifyTeamStoreUpdated() {
  if (typeof window !== "undefined") {
    try {
      window.dispatchEvent(new CustomEvent(EVENT_NAME));
    } catch (e) {}
  }
}

export function subscribeTeamStore(callback) {
  if (typeof window === "undefined") return () => {};
  const handler = () => callback();
  window.addEventListener(EVENT_NAME, handler);
  window.addEventListener("storage", handler);
  return () => {
    window.removeEventListener(EVENT_NAME, handler);
    window.removeEventListener("storage", handler);
  };
}

// ------------------- ROLE & ACCESS CONTROL -------------------

export function isHRorAdmin(user) {
  if (!user) return false;
  const sys = (user.systemRole || "").toLowerCase();
  const r = (user.role || "").toLowerCase();
  return sys === "hr" || sys === "hr manager" || sys === "admin" || r.includes("hr") || r.includes("admin");
}

export function isManagerOrTL(user) {
  if (!user) return false;
  const sys = (user.systemRole || "").toLowerCase();
  const r = (user.role || "").toLowerCase();
  const des = (user.designation || "").toLowerCase();
  return (
    isHRorAdmin(user) ||
    sys === "manager" ||
    sys === "lead" ||
    r.includes("tl") ||
    r.includes("lead") ||
    r.includes("manager") ||
    des.includes("tl") ||
    des.includes("lead") ||
    des.includes("manager")
  );
}

// ------------------- TAB 1: DEPARTMENTS & EMPLOYEES -------------------

// Only a head that was really chosen is shown.
function findDepartmentHead(dept, employees) {
  if (dept.managerId) return employees.find(e => e.id === dept.managerId) || null;
  const name = String(dept.headName || "").trim().toLowerCase();
  if (name) return employees.find(e => String(e.name || "").trim().toLowerCase() === name) || null;
  return employees.find(e => e.isDepartmentHead && (e.dept || e.department) === dept.name) || null;
}

export function getDepartments() {
  const allEmployees = loadAllEmployees();
  const depts = loadDepartmentsList();

  let totalFreshers = 0;
  let totalExperienced = 0;
  let totalExpYears = 0;
  let activeCount = 0;
  let onLeaveCount = 0;

  const departmentCards = depts.map(dept => {
    const deptEmps = allEmployees.filter(e =>
      (e.dept || e.department || "").toLowerCase() === dept.name.toLowerCase() ||
      (e.dept || e.department || "").toLowerCase() === dept.id.toLowerCase()
    );

    let dFreshers = 0;
    let dJunior = 0;
    let dMid = 0;
    let dSenior = 0;

    deptEmps.forEach(emp => {
      const exp = Number(emp.totalExperienceYears) || 0;
      const isFresher = exp < 1 && (!emp.previousCompanies || emp.previousCompanies.length === 0);

      if (isFresher) dFreshers++;
      else if (exp < 3) dJunior++;
      else if (exp < 5) dMid++;
      else dSenior++;

      if (isFresher) totalFreshers++;
      else totalExperienced++;

      totalExpYears += exp;

      if (emp.status === "Active") activeCount++;
      if (emp.status === "On Leave") onLeaveCount++;
    });

    // Department Head
    const headEmp = findDepartmentHead(dept, allEmployees);

    // Avatar stack (first 4)
    const avatarStack = deptEmps.slice(0, 4).map(e => ({
      id: e.id,
      name: e.name,
      avatarUrl: e.profileImage || null
    }));
    const extraCount = Math.max(0, deptEmps.length - 4);

    return {
      id: dept.id,
      name: dept.name,
      icon: dept.icon || "briefcase",
      totalEmployees: deptEmps.length,
      head: headEmp ? {
        id: headEmp.id,
        name: headEmp.name,
        designation: headEmp.designation,
        email: headEmp.email,
        avatarUrl: headEmp.profileImage || null
      } : null,
      avatarStack,
      extraCount,
      breakdown: {
        fresher: dFreshers,
        junior: dJunior,
        mid: dMid,
        senior: dSenior
      },
      employees: deptEmps
    };
  });

  const totalEmployees = allEmployees.length;
  const avgExpYears = totalEmployees > 0 ? (totalExpYears / totalEmployees).toFixed(1) : "0.0";

  return {
    departments: departmentCards,
    overallSummary: {
      totalDepartments: departmentCards.length,
      totalEmployees,
      freshers: totalFreshers,
      experienced: totalExperienced,
      avgExperience: avgExpYears,
      active: activeCount,
      onLeave: onLeaveCount
    }
  };
}

export function getDepartmentEmployees(departmentId, filters = {}, page = 1, pageSize = 12) {
  const allEmployees = loadAllEmployees();
  const depts = loadDepartmentsList();

  const clean = (departmentId || "").toLowerCase();
  const dept = depts.find(d =>
    d.id.toLowerCase() === clean ||
    d.name.toLowerCase() === clean
  );

  if (!dept) {
    return { notFound: true, departmentId };
  }

  const deptEmps = allEmployees.filter(e =>
    (e.dept || e.department || "").toLowerCase() === dept.name.toLowerCase() ||
    (e.dept || e.department || "").toLowerCase() === dept.id.toLowerCase()
  );

  const todayKey = getTodayDateKey();
  const effectiveAttendance = getEffectiveDayRecords(todayKey);

  let freshersCount = 0;
  let experiencedCount = 0;
  let expSum = 0;
  let presentTodayCount = 0;
  let onLeaveCount = 0;

  deptEmps.forEach(emp => {
    const exp = Number(emp.totalExperienceYears) || 0;
    expSum += exp;
    const isFresher = exp < 1 && (!emp.previousCompanies || emp.previousCompanies.length === 0);
    if (isFresher) freshersCount++;
    else experiencedCount++;

    if (emp.status === "On Leave") onLeaveCount++;

    const attRec = effectiveAttendance[emp.id];
    if (attRec && Array.isArray(attRec.sessions) && attRec.sessions.length > 0) {
      presentTodayCount++;
    }
  });

  const avgExperience = deptEmps.length > 0 ? (expSum / deptEmps.length).toFixed(1) : "0.0";

  const {
    search = "",
    designation = "All",
    experienceBand = "All",
    employmentType = "All",
    workMode = "All",
    status = "All",
    sort = "name-asc"
  } = filters;

  const filtered = deptEmps.filter(emp => {
    if (search.trim()) {
      const q = search.trim().toLowerCase();
      const matchName = (emp.name || "").toLowerCase().includes(q);
      const matchId = (emp.id || "").toLowerCase().includes(q);
      const matchEmail = (emp.email || "").toLowerCase().includes(q);
      if (!matchName && !matchId && !matchEmail) return false;
    }

    if (designation !== "All" && emp.designation !== designation) {
      return false;
    }

    if (experienceBand !== "All") {
      const band = getExperienceBand(emp.totalExperienceYears, emp.previousCompanies);
      if (band.id !== experienceBand) return false;
    }

    if (employmentType !== "All" && emp.employmentType !== employmentType) {
      return false;
    }

    if (workMode !== "All" && emp.workMode !== workMode) {
      return false;
    }

    if (status !== "All" && emp.status !== status) {
      return false;
    }

    return true;
  });

  filtered.sort((a, b) => {
    if (sort === "name-asc") return (a.name || "").localeCompare(b.name || "");
    if (sort === "name-desc") return (b.name || "").localeCompare(a.name || "");
    if (sort === "exp-desc") return (b.totalExperienceYears || 0) - (a.totalExperienceYears || 0);
    if (sort === "exp-asc") return (a.totalExperienceYears || 0) - (b.totalExperienceYears || 0);
    if (sort === "joining-desc") return new Date(b.joiningDate || 0) - new Date(a.joiningDate || 0);
    if (sort === "joining-asc") return new Date(a.joiningDate || 0) - new Date(b.joiningDate || 0);
    return 0;
  });

  const p = Math.max(1, Number(page) || 1);
  const size = Math.max(1, Number(pageSize) || 12);
  const totalPages = Math.ceil(filtered.length / size) || 1;
  const paginated = filtered.slice((p - 1) * size, p * size);

  const headEmp = findDepartmentHead(dept, allEmployees);

  return {
    notFound: false,
    department: {
      id: dept.id,
      name: dept.name,
      icon: dept.icon || "briefcase",
      head: headEmp ? {
        id: headEmp.id,
        name: headEmp.name,
        designation: headEmp.designation,
        email: headEmp.email,
        avatarUrl: headEmp.profileImage || null
      } : null,
      totalCount: deptEmps.length
    },
    stats: {
      total: deptEmps.length,
      freshers: freshersCount,
      experienced: experiencedCount,
      avgExperience,
      presentToday: presentTodayCount,
      onLeave: onLeaveCount
    },
    employees: paginated,
    totalFiltered: filtered.length,
    page: p,
    pageSize: size,
    totalPages
  };
}

// ------------------- TAB 2: MY TEAM (HIERARCHY) -------------------

export function getMainTLs() {
  const allEmployees = loadAllEmployees();
  const leaderIds = new Set(allEmployees.map(e => e.reportingToId).filter(Boolean));
  const mainTls = allEmployees.filter(e =>
    e.role === "MAIN_TL" || (!e.reportingToId && leaderIds.has(e.id))
  );

  return mainTls.map(tl => {
    const directReports = allEmployees.filter(e => e.reportingToId === tl.id);
    const directTls = directReports.filter(e => e.role === "TL");
    const allSubordinates = getRecursiveSubordinates(tl.id, allEmployees);

    return {
      ...tl,
      directTlsCount: directTls.length,
      totalEmployeesCount: allSubordinates.length,
      experienceFormatted: formatExperience(tl.totalExperienceYears, tl.previousCompanies),
      tenureFormatted: formatTenureAtCompany(tl.joiningDate),
      directTls
    };
  });
}

export function getRecursiveSubordinates(parentId, allEmps = loadAllEmployees(), seen = new Set([parentId])) {
  const direct = allEmps.filter(e => e.reportingToId === parentId && !seen.has(e.id));
  direct.forEach(e => seen.add(e.id));
  return direct.concat(...direct.map(d => getRecursiveSubordinates(d.id, allEmps, seen)));
}

export function getDirectReports(tlId) {
  const allEmployees = loadAllEmployees();
  const tl = allEmployees.find(e => e.id === tlId);

  if (!tl) return { notFound: true, tlId };

  const direct = allEmployees.filter(e => e.reportingToId === tlId);
  const subTls = direct.filter(e => e.role === "TL");
  const employees = direct.filter(e => e.role !== "TL");

  return {
    notFound: false,
    tl,
    directReports: direct,
    subTls,
    employees,
    totalCount: direct.length
  };
}

export function getTeamTree(mainTlId) {
  const allEmployees = loadAllEmployees();
  const root = allEmployees.find(e => e.id === mainTlId) || allEmployees.find(e => e.role === "MAIN_TL") || allEmployees[0];

  const placed = new Set();
  function buildNode(emp) {
    placed.add(emp.id);
    const children = allEmployees.filter(e => e.reportingToId === emp.id && !placed.has(e.id));
    return {
      id: emp.id,
      name: emp.name,
      role: emp.role,
      designation: emp.designation,
      dept: emp.dept,
      avatarUrl: emp.profileImage || null,
      status: emp.status,
      experience: formatExperience(emp.totalExperienceYears, emp.previousCompanies),
      children: children.map(buildNode)
    };
  }

  return root ? buildNode(root) : null;
}

// ------------------- EMPLOYEE DETAIL PAGE & PRIVACY GUARD -------------------

export function normalizeEmployeeDetail(emp, isHr = false, hasFullAccess = false) {
  if (!emp) return null;

  const id = String(emp.id || emp.employeeId || "").trim();
  const name = typeof emp.name === "object" ? "Employee" : String(emp.name || `${emp.firstName || ""} ${emp.lastName || ""}`.trim() || "Employee");
  const dept = typeof emp.dept === "object" ? (emp.dept?.name || "Not assigned") : String(emp.dept || emp.department || "Not assigned");
  const designation = typeof emp.designation === "object" ? (emp.designation?.title || emp.designation?.name || "Staff Member") : String(emp.designation || "Staff Member");
  const role = typeof emp.role === "object" ? "EMPLOYEE" : String(emp.role || "EMPLOYEE");
  const status = typeof emp.status === "object" ? "Active" : String(emp.status || "Active");
  const mgr = typeof emp.mgr === "object" ? (emp.mgr?.name || "Not assigned") : String(emp.mgr || "Not assigned");

  const formattedAddress = hasFullAccess ? formatAddress(emp.address, "Confidential (Private)") : "Confidential (Private)";
  const formattedEmergency = hasFullAccess ? formatEmergencyContact(emp.emergencyContact, "Confidential") : "Confidential";

  const phone = hasFullAccess ? String(emp.phone || emp.mobile || "Not recorded") : "+91 ••••• •••••";
  const dob = hasFullAccess ? String(emp.dob || "--") : "--";

  // Salary amounts come from the salary structure on the server (see EmployeeDetailPage).
  const salaryString = isHr ? "See salary details" : "Restricted";

  const skills = Array.isArray(emp.skills)
    ? emp.skills.map(s => typeof s === "object" ? (s.name || s.title || String(s)) : String(s))
    : [];

  let certificationsList = [];
  if (Array.isArray(emp.certifications)) {
    certificationsList = emp.certifications.map(c => {
      if (typeof c === "object" && c !== null) {
        return {
          name: String(c.name || c.title || c.certificate || "Certification"),
          issuer: String(c.issuer || c.organization || c.by || "")
        };
      }
      return { name: String(c), issuer: "" };
    });
  } else if (emp.certifications && typeof emp.certifications === "object") {
    certificationsList = [{
      name: String(emp.certifications.name || emp.certifications.title || "Certification"),
      issuer: String(emp.certifications.issuer || emp.certifications.organization || "")
    }];
  } else if (typeof emp.certifications === "string" && emp.certifications.trim()) {
    certificationsList = [{ name: emp.certifications.trim(), issuer: "" }];
  }

  const previousCompanies = Array.isArray(emp.previousCompanies)
    ? emp.previousCompanies.map(c => ({
        company: typeof c === "object" ? (c.company || c.name || "-") : String(c),
        role: typeof c === "object" ? (c.role || c.designation || "-") : "-",
        duration: typeof c === "object" ? (c.duration || "-") : "-"
      }))
    : [];

  let educationList = [];
  if (Array.isArray(emp.education)) {
    educationList = emp.education.map(ed => {
      if (typeof ed === "object" && ed !== null) {
        return {
          degree: String(ed.degree || ed.qualification || ed.title || "Degree"),
          institution: String(ed.institution || ed.university || ed.college || "-"),
          year: String(ed.year || ed.passYear || "-")
        };
      }
      const parts = String(ed).split(" - ");
      return { degree: parts[0] || String(ed), institution: parts[1] || "-", year: "-" };
    });
  } else if (emp.education && typeof emp.education === "object") {
    educationList = [{
      degree: String(emp.education.degree || emp.education.qualification || emp.education.title || "Degree"),
      institution: String(emp.education.institution || emp.education.university || emp.education.college || "-"),
      year: String(emp.education.year || emp.education.passYear || "-")
    }];
  } else if (typeof emp.education === "string" && emp.education.trim()) {
    const parts = emp.education.trim().split(" - ");
    educationList = [{
      degree: parts[0] || emp.education.trim(),
      institution: parts[1] || "-",
      year: "-"
    }];
  } else {
    educationList = [];
  }

  const primaryEducation = educationList[0]?.degree ? `${educationList[0].degree}${educationList[0].institution !== "-" ? ` - ${educationList[0].institution}` : ""}` : "Not recorded";

  return {
    ...emp,
    id,
    employeeId: id,
    name,
    email: String(emp.email || ""),
    phone,
    dob,
    dept,
    department: dept,
    designation,
    role,
    status,
    mgr,
    employmentType: String(emp.employmentType || "Full-Time"),
    workMode: String(emp.workMode || "Office"),
    probationStatus: String(emp.probationStatus || "Confirmed"),
    joiningDate: String(emp.joiningDate || emp.joined || "2021-03-12"),
    location: String(emp.location || "Hyderabad HQ"),
    gender: String(emp.gender || "Not specified"),
    bloodGroup: String(emp.bloodGroup || "Not recorded"),
    totalExperienceYears: Number(emp.totalExperienceYears) || 0,
    address: formattedAddress,
    emergencyContact: formattedEmergency,
    salary: salaryString,
    skills,
    certifications: certificationsList.map(c => c.name),
    certificationsList,
    previousCompanies,
    education: primaryEducation,
    educationList,
    canViewDocuments: hasFullAccess
  };
}

export function getEmployeeDetail(employeeId, viewer) {
  const allEmployees = loadAllEmployees();
  const emp = allEmployees.find(e => {
    const eid = String(e.id || e.employeeId || "").trim().toLowerCase();
    const target = String(employeeId || "").trim().toLowerCase();
    return eid === target;
  });

  if (!emp) {
    return { notFound: true, employeeId };
  }

  const isHr = isHRorAdmin(viewer);
  const isSelf = String(viewer?.employeeId || viewer?.id || "").trim().toLowerCase() === String(emp.id || emp.employeeId || "").trim().toLowerCase();
  const isDirectManager = String(emp.reportingToId || "").trim().toLowerCase() === String(viewer?.employeeId || viewer?.id || "").trim().toLowerCase();
  const hasFullAccess = isHr || isSelf || isDirectManager;

  const safeData = normalizeEmployeeDetail(emp, isHr, hasFullAccess);

  const hierarchyChain = [];
  let currentParentId = emp.reportingToId;
  const visited = new Set([emp.id]);

  while (currentParentId && !visited.has(currentParentId)) {
    visited.add(currentParentId);
    const parent = allEmployees.find(e => e.id === currentParentId);
    if (parent) {
      hierarchyChain.unshift({
        id: String(parent.id),
        name: typeof parent.name === "object" ? "Lead" : String(parent.name || "Lead"),
        role: typeof parent.role === "object" ? "TL" : String(parent.role || "TL"),
        designation: typeof parent.designation === "object" ? (parent.designation?.title || parent.designation?.name || "Lead") : String(parent.designation || "Lead")
      });
      currentParentId = parent.reportingToId;
    } else {
      break;
    }
  }

  const reportingRaw = allEmployees.find(e => e.id === emp.reportingToId) || null;
  const reportingTL = reportingRaw ? {
    id: String(reportingRaw.id),
    name: typeof reportingRaw.name === "object" ? "Lead" : String(reportingRaw.name || "Lead"),
    designation: typeof reportingRaw.designation === "object" ? (reportingRaw.designation?.title || "Lead") : String(reportingRaw.designation || "Lead")
  } : null;

  let attendanceSummary = null;
  try {
    const today = new Date();
    attendanceSummary = getMyAttendance({
      year: today.getFullYear(),
      month: today.getMonth() + 1,
      user: safeData
    });
  } catch (e) {}

  return {
    notFound: false,
    employee: safeData,
    hierarchyChain,
    reportingTL,
    attendanceSummary,
    hasFullAccess,
    isHr
  };
}

// ------------------- HIERARCHY VALIDATION & MUTATIONS -------------------

export function validateHierarchyNoCycles(employeeId, targetReportingToId, allEmps = loadAllEmployees()) {
  if (!targetReportingToId) return true;
  if (employeeId === targetReportingToId) return false;

  let curr = targetReportingToId;
  const visited = new Set([employeeId]);

  while (curr) {
    if (visited.has(curr)) return false;
    visited.add(curr);
    const parent = allEmps.find(e => e.id === curr);
    curr = parent?.reportingToId || null;
  }
  return true;
}

const ACCESS_ROLES = { MAIN_TL: "MANAGER", TL: "TEAM_LEAD", EMPLOYEE: "EMPLOYEE" };

function failure(err, fallback) {
  return { ok: false, error: err?.data?.message || err?.message || fallback };
}

// The part of the form that belongs to the employee's profile on the server.
function profileFrom(data, employees) {
  const lead = employees.find(e => e.id === data.reportingToId);
  return {
    firstName: data.firstName.trim(),
    lastName: data.lastName.trim(),
    reportingManagerId: data.reportingToId || "",
    reportingManager: lead?.name || "",
    ...(lead?.role === "TL" ? { teamLeadId: lead.id, teamLeadName: lead.name } : {}),
    type: data.employmentType,
    employmentType: data.employmentType,
    status: data.status,
    totalExperienceYears: data.totalExperienceYears,
    previousCompanies: data.previousCompanies,
    skills: data.skills,
    dob: data.dob || "",
    gender: data.gender || "",
    location: data.location || "",
    notes: data.notes || "",
  };
}

async function reloadEmployees() {
  await syncEmployeesFromApi();
  notifyTeamStoreUpdated();
}

export async function addEmployee(data) {
  const employees = loadAllEmployees();
  try {
    const res = await apiClient.post("/v1/employees", {
      name: data.name,
      workEmail: data.email.trim().toLowerCase(),
      department: data.department,
      designation: data.designation.trim(),
      role: ACCESS_ROLES[data.role] || "EMPLOYEE",
      phone: data.phone || undefined,
      workMode: data.workMode || undefined,
      joiningDate: data.joiningDate || undefined,
      sendCredentialsEmail: true,
      loginUrl: `${window.location.origin}/login`,
      profile: profileFrom(data, employees),
    });
    await reloadEmployees();
    const id = res?.id || res?.data?.id;
    return { ok: true, employee: loadAllEmployees().find(e => e.id === id) || { ...data, id }, message: `Added ${data.name}.` };
  } catch (err) {
    return failure(err, "The employee was not saved.");
  }
}

export async function updateEmployee(employeeId, updates) {
  const list = loadAllEmployees();
  const before = list.find(e => e.id === employeeId || e.employeeId === employeeId);
  if (!before) return { ok: false, error: "Employee not found." };
  if (!validateHierarchyNoCycles(before.id, updates.reportingToId, list)) {
    return { ok: false, error: "This person already reports to the employee, so they cannot be the manager." };
  }

  try {
    await apiClient.patch(`/v1/employees/${encodeURIComponent(before.id)}`, {
      name: updates.name,
      department: updates.department,
      designation: updates.designation.trim(),
      // HR and Admin accounts keep their role here. It is changed only when the level was changed.
      ...(updates.role !== before.role ? { role: ACCESS_ROLES[updates.role] || "EMPLOYEE" } : {}),
      phone: updates.phone,
      workMode: updates.workMode || undefined,
      joiningDate: updates.joiningDate || undefined,
      isActive: updates.status === "Inactive" ? 0 : 1,
      profile: profileFrom(updates, list),
    });
    await reloadEmployees();
    logEvent({
      action: "edit_employee",
      category: "Data changes",
      module: "Teams",
      description: `Updated profile & records for ${updates.name} (${before.id})`,
      target: { type: "Employee", id: before.id, name: updates.name },
      metadata: { diff: diffObjects(before, { ...before, ...updates }) },
      status: "Success"
    });
    return { ok: true, employee: loadAllEmployees().find(e => e.id === before.id) || before, message: `Updated details for ${updates.name}.` };
  } catch (err) {
    return failure(err, "The changes were not saved.");
  }
}

export async function deleteEmployee(employeeId, currentUser) {
  const list = loadAllEmployees();
  const idx = list.findIndex(e => e.id === employeeId || e.employeeId === employeeId);
  if (idx === -1) return { ok: false, error: "Employee not found." };

  const emp = list[idx];
  const targetId = emp.id || emp.employeeId || employeeId;

  if (hasBackendSession()) {
    try {
      await apiClient.delete(`/v1/employees/${encodeURIComponent(targetId)}`);
    } catch (err) {
      if (err?.status !== 404) {
        return {
          ok: false,
          error: err?.data?.message || err?.message || "Failed to delete employee from database.",
        };
      }
    }
  }

  const nextList = list.filter((_, i) => i !== idx);
  saveAllEmployees(nextList);
  window.dispatchEvent(new Event("hrms_employees_updated"));

  try {
    logEvent({
      action: "delete_employee",
      category: "Data changes",
      module: "Teams",
      description: `Deleted employee record for ${emp.name} (${emp.id})`,
      target: { type: "Employee", id: emp.id, name: emp.name },
      user: currentUser,
      status: "Success",
      isSensitive: true
    });
  } catch (e) {}

  if (hasBackendSession()) {
    syncEmployeesFromApi().catch(() => {});
  }

  return { ok: true, employee: emp, message: `Deleted employee record for ${emp.name}.` };
}

function departmentCode(name, taken) {
  const words = name.toUpperCase().split(/[^A-Z0-9]+/).filter(Boolean);
  const base = (words.length > 1 ? words.map(w => w[0]).join("") : (words[0] || "DEPT").slice(0, 4)) || "DEPT";
  let code = base;
  for (let n = 2; taken.has(code); n += 1) code = `${base}${n}`;
  return code;
}

export async function addDepartment({ name, description = "", headId = "", headName = "" }) {
  const cleanName = String(name || "").trim();
  if (!cleanName) return { ok: false, error: "Department name is required." };

  const list = loadDepartmentsList();
  if (list.some(d => d.name.toLowerCase() === cleanName.toLowerCase())) {
    return { ok: false, error: "A department with this name already exists." };
  }

  try {
    const res = await apiClient.post("/v1/departments", {
      name: cleanName,
      code: departmentCode(cleanName, new Set(list.map(d => String(d.code || "").toUpperCase()))),
      description,
      headName: headName || undefined,
      managerId: headId || undefined,
    });
    await syncTeamFromApi();
    const id = res?.id || res?.data?.id;
    return { ok: true, department: loadDepartmentsList().find(d => d.id === id) || { id, name: cleanName }, message: `Department "${cleanName}" created.` };
  } catch (err) {
    return failure(err, "The department was not saved.");
  }
}
