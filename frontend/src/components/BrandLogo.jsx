import React from 'react';
import { useTheme } from '../context/ThemeContext.jsx';
import { AuthContext } from '../auth/AuthContext.jsx';

// The company that runs the platform (shown to the Super Admin, on the login page and to its own staff).
const PLATFORM_BRAND = (import.meta.env.VITE_PLATFORM_BRAND || 'Technomold').trim().toLowerCase();

function initials(name) {
  return String(name || '')
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join('');
}

const DEFAULT_DARK_LOGO_URLS = new Set([
  '/technomold-logo.png',
  '/technomold-logo-dark.png',
  '/technomold-logo-transparent.png',
  '/technomold-sidebar-transparent.png',
]);

/**
 * Renders the Technomold logo appropriate for the current theme (dark vs light),
 * or a custom uploaded tenant logo when provided.
 */
export function BrandLogo({
  customSrc = null,
  alt = 'Technomold IT Solutions Pvt Ltd',
  className = 'block w-[var(--brand-logo-w,198px)] h-[var(--brand-logo-h,44px)] max-w-full object-contain select-none',
  style,
}) {
  const { isLight } = useTheme();
  const auth = React.useContext(AuthContext);

  const isCustomUpload =
    Boolean(customSrc) &&
    !DEFAULT_DARK_LOGO_URLS.has(customSrc) &&
    customSrc !== '/technomold-logo-light.png' &&
    !String(customSrc).includes('technomold-logo');

  if (isCustomUpload) {
    return <img src={customSrc} alt={alt} className={className} style={style} />;
  }

  // A customer company without its own logo sees its own name, never the platform owner's logo.
  const companyName = String(auth?.user?.companyName || '').trim();
  const isCustomerCompany = companyName && !companyName.toLowerCase().includes(PLATFORM_BRAND);
  if (isCustomerCompany) {
    return (
      <span
        className={`${className} inline-flex items-center gap-2 overflow-hidden`}
        style={style}
        role="img"
        aria-label={companyName}
        title={companyName}
      >
        <span
          className="inline-flex items-center justify-center shrink-0 rounded-lg font-bold text-white"
          style={{ width: 34, height: 34, background: 'var(--accent, #0f766e)', fontSize: 13 }}
        >
          {initials(companyName)}
        </span>
        <span className="font-semibold truncate" style={{ fontSize: 15, color: 'var(--ink, #0f172a)' }}>
          {companyName}
        </span>
      </span>
    );
  }

  return (
    <img
      src={isLight ? '/technomold-logo-light.png' : '/technomold-logo-dark.png'}
      alt={alt}
      className={className}
      style={style}
    />
  );
}

export default BrandLogo;
