import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest, getStoredRefreshToken, getStoredToken, setStoredRefreshToken, setStoredToken } from "./client.js";

function makeMemoryStorage() {
  const store = new Map();
  return {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
    clear: () => store.clear(),
  };
}

if (typeof globalThis.localStorage === "undefined") {
  Object.defineProperty(globalThis, "localStorage", { value: makeMemoryStorage(), configurable: true });
}
if (typeof globalThis.sessionStorage === "undefined") {
  Object.defineProperty(globalThis, "sessionStorage", { value: makeMemoryStorage(), configurable: true });
}
if (typeof globalThis.window === "undefined") {
  Object.defineProperty(globalThis, "window", {
    value: {
      localStorage: globalThis.localStorage,
      sessionStorage: globalThis.sessionStorage,
      dispatchEvent: () => true,
      addEventListener: () => {},
      removeEventListener: () => {},
    },
    configurable: true,
  });
}

const srcDir = resolve(process.cwd(), "src");

describe("AUD-P1-15: Frontend integration, single-flight refresh, and error handling regressions", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it("Finding B: concurrent 401 responses trigger a single /v1/auth/refresh request and retry", async () => {
    setStoredToken("expired-access");
    setStoredRefreshToken("valid-refresh");

    let refreshCalls = 0;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (url, opts) => {
      const auth = opts?.headers?.Authorization || "";
      if (String(url).includes("/v1/auth/refresh")) {
        refreshCalls += 1;
        await new Promise((r) => setTimeout(r, 20));
        return new Response(
          JSON.stringify({ accessToken: "new-access", refreshToken: "new-refresh" }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (auth === "Bearer expired-access") {
        return new Response(JSON.stringify({ message: "Expired" }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    const [a, b] = await Promise.all([apiRequest("/v1/employees"), apiRequest("/v1/departments")]);
    expect(a.ok).toBe(true);
    expect(b.ok).toBe(true);
    expect(refreshCalls).toBe(1);
    expect(getStoredToken()).toBe("new-access");
    expect(getStoredRefreshToken()).toBe("new-refresh");
    expect(fetchMock).toHaveBeenCalledTimes(5);
  });

  it("Finding B: failed refresh clears tokens and does not loop infinitely", async () => {
    setStoredToken("expired-access");
    setStoredRefreshToken("bad-refresh");

    let refreshCalls = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      if (String(url).includes("/v1/auth/refresh")) {
        refreshCalls += 1;
        return new Response(JSON.stringify({ message: "Invalid refresh" }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify({ message: "Unauthorized" }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      });
    });

    await expect(apiRequest("/v1/employees")).rejects.toThrow();
    expect(refreshCalls).toBe(1);
    expect(getStoredToken()).toBeFalsy();
    expect(getStoredRefreshToken()).toBeFalsy();
  });

  it("Finding C: Integrations.jsx uses backend-aligned hrms-integration-* keys", () => {
    const src = readFileSync(resolve(srcDir, "modules/admin/pages/Integrations.jsx"), "utf8");
    expect(src).not.toContain("hrms_org_integration_");
    expect(src).toContain('"hrms-integration-logs"');
    expect(src).toContain('"hrms-integration-webhooks"');
  });

  it("Finding D: Admin Dashboard does not swallow punch errors or link to missing /admin/documents/records", () => {
    const src = readFileSync(resolve(srcDir, "modules/admin/pages/Dashboard.jsx"), "utf8");
    expect(src).not.toContain("/admin/documents/records");
    expect(src).not.toMatch(/punchInToApi\([\s\S]*?\)\.catch\(\(\) => \{\s*\}\)/);
    expect(src).not.toMatch(/punchOutToApi\([\s\S]*?\)\.catch\(\(\) => \{\s*\}\)/);
    expect(src).not.toMatch(/startBreakToApi\([\s\S]*?\)\.catch\(\(\) => \{\s*\}\)/);
    expect(src).not.toMatch(/endBreakToApi\([\s\S]*?\)\.catch\(\(\) => \{\s*\}\)/);
  });

  it("Finding E: Employee PayrollPage removes hardcoded demo F&F settlement values", () => {
    const src = readFileSync(resolve(srcDir, "modules/employee/pages/PayrollPage.jsx"), "utf8");
    expect(src).not.toContain("Gratuity (Demo)");
    expect(src).not.toContain("Leave Encashment (Demo)");
    expect(src).not.toContain('"179000"');
    expect(src).not.toContain("₹1,79,000");
  });
});
