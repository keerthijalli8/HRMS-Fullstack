/**
 * The signed-in administrator, taken from the login session.
 *
 * Earlier versions kept a separate browser copy that anyone could type into,
 * so audit entries and approvals could carry a different name than the person
 * who was signed in. AdminModuleRoutes now sets this from the session.
 */
let current = null;

// The old browser copy is no longer read. It is removed here so it stops being shared between users.
if (typeof window !== "undefined") window.localStorage.removeItem("hrms-admin-profile");

export function setAdminProfile(user) {
  current = user || null;
}

export function readAdminProfile() {
  const profile = current?.profile || {};
  return {
    name: current?.name || "",
    id: current?.employeeId || "",
    employeeId: current?.employeeId || "",
    email: current?.email || "",
    role: current?.primaryRole || current?.role || "",
    designation: current?.designation || "Organization Admin",
    department: current?.department || "",
    photo: current?.avatarUrl || "",
    phone: current?.phone || profile.mobile || "",
  };
}
