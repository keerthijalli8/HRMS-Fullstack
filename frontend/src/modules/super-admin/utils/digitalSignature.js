import { appAlert } from "../../../components/AppDialog.jsx";

const PROFILE_STORAGE_KEY = "superAdminProfile";

const readProfile = () => {
  const stored = window.localStorage.getItem(PROFILE_STORAGE_KEY);
  if (!stored) return {};
  const profile = JSON.parse(stored);
  if (!profile || typeof profile !== "object" || Array.isArray(profile)) {
    throw new Error("The Super Admin profile data is invalid.");
  }
  return profile;
};

const getDisplayName = (profile) =>
  [profile.firstName, profile.lastName].filter(Boolean).join(" ").trim() ||
  String(profile.name || window.localStorage.getItem("superAdminFirstName") || "Super Admin").trim();

export const getSuperAdminAuthorization = (profile = readProfile()) => {
  const signature = typeof profile.signature === "string" ? profile.signature : "";
  return {
    configured: Boolean(signature),
    signature,
    name: getDisplayName(profile),
    designation: String(profile.designation || "Super Admin").trim(),
    date: new Date().toLocaleDateString("en-IN", {
      day: "2-digit",
      month: "short",
      year: "numeric",
    }),
  };
};

export const requireSuperAdminAuthorization = () => {
  let authorization;
  try {
    authorization = getSuperAdminAuthorization();
  } catch (error) {
    console.error("Unable to read the Super Admin profile for authorization.", error);
    appAlert("Unable to read your Super Admin profile. Please review Profile settings and try again.", "Profile Error");
    return null;
  }

  if (!authorization.configured) {
    appAlert("Please configure and save your digital signature in Super Admin Profile before downloading this file.", "Signature Required");
    return null;
  }

  return authorization;
};

const escapeCsvCell = (value) => {
  const text = String(value ?? "");
  const safe = /^[\s]*[=+\-@]/.test(text) ? `'${text}` : text;
  return `"${safe.replace(/"/g, '""')}"`;
};

export const downloadAuthorizedCsv = (filename, reportCsv) => {
  const authorization = requireSuperAdminAuthorization();
  if (!authorization) return false;

  const authorizationRows = [
    [],
    ["Authorized by", authorization.name],
    ["Designation", authorization.designation],
    ["Digital Signature", authorization.signature],
    ["Authorization Date", authorization.date],
  ];
  const authorizationCsv = authorizationRows
    .map((row) => row.map(escapeCsvCell).join(","))
    .join("\r\n");
  const separator = reportCsv && !reportCsv.endsWith("\n") ? "\r\n" : "";

  try {
    const blob = new Blob(
      ["\uFEFF", reportCsv, separator, authorizationCsv],
      { type: "text/csv;charset=utf-8;" }
    );
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    return true;
  } catch (error) {
    console.error("Unable to download the authorized CSV file.", error);
    appAlert("Unable to download this authorized file. Please try again.", "Download Error");
    return false;
  }
};
