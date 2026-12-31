import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest, setStoredRefreshToken, setStoredToken } from "./client.js";

function makeMemoryStorage() {
  const store = new Map();
  return {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
    clear: () => store.clear(),
  };
}

const dispatchedEvents = [];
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
      dispatchEvent: (evt) => {
        dispatchedEvents.push(evt);
        return true;
      },
      addEventListener: () => {},
      removeEventListener: () => {},
    },
    configurable: true,
  });
}

describe("Batch 9: Frontend API error-state regression coverage", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    dispatchedEvents.length = 0;
    setStoredToken("valid-jwt");
    setStoredRefreshToken(null);
    vi.restoreAllMocks();
  });

  it("handles HTTP 400 validation errors with backend message and code", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ message: "Invalid leave dates", code: "VALIDATION_ERROR" }), {
        status: 400,
        headers: { "Content-Type": "application/json" },
      })
    );
    await expect(apiRequest("/v1/leaves", { method: "POST", body: {} })).rejects.toMatchObject({
      status: 400,
      code: "VALIDATION_ERROR",
      message: "Invalid leave dates",
    });
  });

  it("dispatches hrms:auth-error on HTTP 401 unauthorized response", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ error: "Session expired", code: "TOKEN_EXPIRED" }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      })
    );
    await expect(apiRequest("/v1/employees")).rejects.toMatchObject({ status: 401 });
    expect(dispatchedEvents.some((e) => e.type === "hrms:auth-error")).toBe(true);
  });

  it("dispatches hrms:permission-denied on HTTP 403 forbidden response", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ error: "Forbidden", code: "ADMIN_ROLE_REQUIRED" }), {
        status: 403,
        headers: { "Content-Type": "application/json" },
      })
    );
    await expect(apiRequest("/v1/payroll/bonuses")).rejects.toMatchObject({
      status: 403,
      code: "ADMIN_ROLE_REQUIRED",
    });
    expect(dispatchedEvents.some((e) => e.type === "hrms:permission-denied")).toBe(true);
  });

  it("handles HTTP 404 not-found responses cleanly", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ message: "Payroll run not found." }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      })
    );
    await expect(apiRequest("/v1/payroll/runs/MISSING")).rejects.toMatchObject({
      status: 404,
      message: "Payroll run not found.",
    });
  });

  it("surfaces clear fallback message on HTTP 500 internal server error", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("", { status: 500, headers: { "Content-Type": "application/json" } })
    );
    await expect(apiRequest("/v1/departments")).rejects.toMatchObject({
      status: 500,
      message: "Backend API returned an internal server error (HTTP 500).",
    });
  });

  it("surfaces clear unreachable message on HTTP 503 proxy failure", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("", { status: 503, headers: { "Content-Type": "application/json" } })
    );
    await expect(apiRequest("/v1/health")).rejects.toMatchObject({
      status: 503,
      message: "Backend API server is unreachable. Start the backend server and try again.",
    });
  });

  it("propagates network failures and request timeouts (AbortError)", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(apiRequest("/v1/employees")).rejects.toThrow("Failed to fetch");

    const abortErr = new DOMException("The operation was aborted.", "AbortError");
    vi.spyOn(globalThis, "fetch").mockRejectedValueOnce(abortErr);
    await expect(apiRequest("/v1/employees")).rejects.toMatchObject({ name: "AbortError" });
  });
});
