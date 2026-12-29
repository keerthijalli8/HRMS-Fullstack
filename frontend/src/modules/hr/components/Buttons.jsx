import React from 'react';
import { Icon } from './Icon.jsx';

// Primary & Secondary Buttons matching Monsoon Glass system
export const PrimaryButton = ({ children, onClick, icon, className = "", type = "button", disabled = false, ...rest }) => (
  <button
    type={type}
    disabled={disabled}
    onClick={onClick}
    className={`bg-accent text-on-accent rounded-xl text-xs font-semibold px-3.5 py-2 inline-flex items-center justify-center gap-1.5 hover:brightness-105 active:scale-[0.99] transition shadow-sm cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap ${className}`}
    {...rest}
  >
    {icon && <Icon name={icon} className="w-3.5 h-3.5 text-on-accent shrink-0" />}
    {children}
  </button>
);

export const SecondaryButton = ({ children, onClick, icon, className = "", type = "button", disabled = false, ...rest }) => (
  <button
    type={type}
    disabled={disabled}
    onClick={onClick}
    className={`hr-surface-soft rounded-xl text-xs text-ink font-medium px-3.5 py-2 inline-flex items-center justify-center gap-1.5 hover:text-accent hover:brightness-95 active:scale-[0.99] transition cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap ${className}`}
    {...rest}
  >
    {icon && <Icon name={icon} className="w-3.5 h-3.5 text-muted shrink-0" />}
    {children}
  </button>
);

export { QuickActionButton } from './QuickActionButton.jsx';
