import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const adminPagesDir = resolve(process.cwd(), "src/modules/admin/pages");

describe("AUD-P0-02: getStoredToken import regression", () => {
  for (const filename of ["Leaves.jsx", "Payroll.jsx"]) {
    it(`${filename} imports getStoredToken from api/index.js when calling it`, () => {
      const source = readFileSync(resolve(adminPagesDir, filename), "utf8");
      const callsGetStoredToken = /\bgetStoredToken\s*\(/.test(source);
      expect(callsGetStoredToken).toBe(true);
      expect(source).toMatch(
        /import\s*\{[^}]*\bgetStoredToken\b[^}]*\}\s*from\s*["']\.\.\/\.\.\/\.\.\/api\/index\.js["']/
      );
    });
  }
});
