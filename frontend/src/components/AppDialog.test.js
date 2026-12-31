import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { appAlert, appConfirm, appPrompt } from "./AppDialog.jsx";

describe("Batch 9.1: AppDialog & DialogProvider accessibility and API regressions", () => {
  const src = readFileSync(resolve(process.cwd(), "src/components/AppDialog.jsx"), "utf8");

  it("exposes accessible dialog attributes, Escape cancel, focus trap, and destructive focus safety", () => {
    expect(src).toContain('role="dialog"');
    expect(src).toContain('aria-modal="true"');
    expect(src).toContain('aria-labelledby="app-dialog-title"');
    expect(src).toContain('event.key === "Escape"');
    expect(src).toContain('event.key === "Tab"');
    expect(src).toContain("destructive && cancelBtnRef.current");
    expect(src).toContain("prevFocusRef.current.focus()");
    expect(src).toContain("This field is required.");
    expect(src).toContain("if (submitting) return;");
  });

  it("resolves safely when invoked without mounted provider (e.g., SSR/unit test)", async () => {
    expect(await appAlert("Hello")).toBeUndefined();
    expect(await appConfirm("Delete?")).toBe(false);
    expect(await appPrompt("Reason?")).toBeNull();
  });

  it("DialogProvider is mounted at root in App.jsx", () => {
    const appSrc = readFileSync(resolve(process.cwd(), "src/App.jsx"), "utf8");
    expect(appSrc).toContain("<DialogProvider>");
    expect(appSrc).toContain("</DialogProvider>");
  });
});
