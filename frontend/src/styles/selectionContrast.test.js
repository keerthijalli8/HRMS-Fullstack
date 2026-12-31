import { describe, it, expect } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

function hexToRgb(hex) {
  const clean = hex.replace('#', '');
  return [
    parseInt(clean.slice(0, 2), 16),
    parseInt(clean.slice(2, 4), 16),
    parseInt(clean.slice(4, 6), 16),
  ];
}

function relativeLuminance(hex) {
  const [r, g, b] = hexToRgb(hex).map((v) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrastRatio(hex1, hex2) {
  const l1 = relativeLuminance(hex1);
  const l2 = relativeLuminance(hex2);
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}

describe('BUG-10-10: Text selection highlight contrast', () => {
  const stylesDir = path.resolve(process.cwd(), 'src/styles');
  const tokensCss = fs.readFileSync(path.join(stylesDir, 'tokens.css'), 'utf8');
  const baseCss = fs.readFileSync(path.join(stylesDir, 'base.css'), 'utf8');
  const itAdminCss = fs.readFileSync(path.resolve(process.cwd(), 'src/modules/it-admin/index.css'), 'utf8');
  const teamLeadCss = fs.readFileSync(path.resolve(process.cwd(), 'src/modules/team-lead/index.css'), 'utf8');

  it('defines global ::selection and ::-moz-selection rules using theme tokens', () => {
    expect(baseCss).toMatch(/::selection\s*\{[^}]*--selection-bg/s);
    expect(baseCss).toMatch(/::-moz-selection\s*\{[^}]*--selection-bg/s);
  });

  it('replaces low-contrast module-specific selection overrides', () => {
    expect(itAdminCss).not.toMatch(/\.mod-it\s+::selection\s*\{[^}]*--accent-soft/s);
    expect(teamLeadCss).not.toMatch(/::selection\s*\{[^}]*rgba\(110,\s*231,\s*208,\s*0\.25\)/s);
  });

  it('meets WCAG AA (>= 4.5:1) contrast for light and dark selection tokens', () => {
    const bgMatches = [...tokensCss.matchAll(/--selection-bg:\s*(#[0-9a-fA-F]{6})/g)].map((m) => m[1]);
    const inkMatches = [...tokensCss.matchAll(/--selection-ink:\s*(#[0-9a-fA-F]{6})/g)].map((m) => m[1]);
    expect(bgMatches.length).toBeGreaterThanOrEqual(2);
    expect(inkMatches.length).toBeGreaterThanOrEqual(2);

    // Light theme: foreground vs selection bg, and selection bg vs #ffffff page
    expect(contrastRatio(inkMatches[0], bgMatches[0])).toBeGreaterThanOrEqual(4.5);
    expect(contrastRatio(bgMatches[0], '#ffffff')).toBeGreaterThanOrEqual(4.5);

    // Dark theme: foreground vs selection bg, and selection bg vs #0f172a page & #1e293b card
    expect(contrastRatio(inkMatches[1], bgMatches[1])).toBeGreaterThanOrEqual(4.5);
    expect(contrastRatio(bgMatches[1], '#0f172a')).toBeGreaterThanOrEqual(4.5);
    expect(contrastRatio(bgMatches[1], '#1e293b')).toBeGreaterThanOrEqual(4.5);
  });
});
