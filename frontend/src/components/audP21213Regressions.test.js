import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { ErrorBoundary } from "./ErrorBoundary.jsx";

const srcDir = resolve(process.cwd(), "src");

describe("AUD-P2-12 & AUD-P2-13: Route guard, error handling, role checks & ErrorBoundary regressions", () => {
  it("AUD-P2-12: Manager payroll route is wrapped in ModuleAccessGuard", () => {
    const src = readFileSync(resolve(srcDir, "modules/manager/ManagerModuleRoutes.jsx"), "utf8");
    expect(src).toMatch(
      /path="payroll"[\s\S]*?<ModuleAccessGuard\s+module="Payroll"/
    );
  });

  it("AUD-P2-12: WorkflowManagement recognizes ADMIN and SUPER_ADMIN roles without stale Supabase messages", () => {
    const src = readFileSync(resolve(srcDir, "modules/admin/pages/WorkflowManagement.jsx"), "utf8");
    expect(src).toContain('"ADMIN"');
    expect(src).toContain('"SUPER ADMIN"');
    expect(src).not.toContain("Supabase");
  });

  it("AUD-P2-12: HrConfiguration and OrganizationAdmin surface API errors instead of swallowing them", () => {
    const hrCfg = readFileSync(resolve(srcDir, "modules/admin/pages/HrConfiguration.jsx"), "utf8");
    expect(hrCfg).not.toMatch(/\/v1\/shifts\/[^\n]*\.catch\(\(\) => \{\}\)/);
    expect(hrCfg).toContain("Failed to update shift status.");
    expect(hrCfg).toContain("Failed to delete shift.");

    const orgAdmin = readFileSync(resolve(srcDir, "modules/admin/pages/OrganizationAdmin.jsx"), "utf8");
    expect(orgAdmin).not.toMatch(/\/v1\/employees\/[^\n]*\.catch\(\(\) => \{\}\)/);
    expect(orgAdmin).toContain("Failed to delete user account.");

    const emps = readFileSync(resolve(srcDir, "modules/admin/pages/Employees.jsx"), "utf8");
    expect(emps).toContain("Failed to save employee changes to the backend.");
    expect(emps).toContain("Failed to delete employee in the backend.");
  });

  it("AUD-P2-12: Settings.jsx persists Company, Working Hours, Leave Policy & Notifications via /state/hrms-admin-settings", () => {
    const src = readFileSync(resolve(srcDir, "modules/admin/pages/Settings.jsx"), "utf8");
    expect(src).toContain('.get("/state/hrms-admin-settings")');
    expect(src).toContain('.put("/state/hrms-admin-settings"');
    expect(src).toContain("company,");
    expect(src).toContain("policies,");
    expect(src).toContain("notifications,");
    expect(src).toContain("enter a non-negative number");
  });

  it("AUD-P2-13: App.jsx wraps root and Admin/Super Admin/IT Admin/Employee portals in ErrorBoundary", () => {
    const src = readFileSync(resolve(srcDir, "App.jsx"), "utf8");
    expect(src).toContain('<ErrorBoundary label="Application">');
    expect(src).toContain('<ErrorBoundary label="Super Admin Portal">');
    expect(src).toContain('<ErrorBoundary label="Admin Portal">');
    expect(src).toContain('<ErrorBoundary label="IT Admin Portal">');
    expect(src).toContain('<ErrorBoundary label="Employee Portal">');
  });

  it("AUD-P2-13: shared ErrorBoundary.getDerivedStateFromError captures render errors", () => {
    const err = new Error("Boom");
    expect(ErrorBoundary.getDerivedStateFromError(err)).toEqual({
      hasError: true,
      error: err,
    });
  });
});
