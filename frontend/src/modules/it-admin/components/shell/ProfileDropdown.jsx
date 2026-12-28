import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../../../auth/AuthContext.jsx';
import { Avatar } from '../shared/Avatar';

const LINKS = [
  ['My profile', '/it-admin/my-space?view=profile'],
  ['My attendance', '/it-admin/my-space?view=attendance'],
  ['My leave', '/it-admin/my-space?view=leave'],
  ['My payslips', '/it-admin/my-space?view=payslips'],
  ['Password and sessions', '/it-admin/my-space?view=security'],
  ['Settings', '/it-admin/settings'],
];

const ITEM = 'block w-full rounded-lg px-3 py-2 text-left text-[13px] text-ink hover:bg-surface2';

export function ProfileDropdown() {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const close = (event) => {
      if (event.type === 'keydown' ? event.key === 'Escape' : !rootRef.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener('pointerdown', close);
    document.addEventListener('keydown', close);
    return () => {
      document.removeEventListener('pointerdown', close);
      document.removeEventListener('keydown', close);
    };
  }, [open]);

  return (
    <div className="relative" ref={rootRef}>
      <button type="button" aria-haspopup="true" aria-expanded={open} aria-label={`Profile menu for ${user?.name || 'your account'}`} onClick={() => setOpen(!open)} className="rounded-full">
        <Avatar name={user?.name || ''} src={user?.avatarUrl} size={32} />
      </button>
      {open && (
        <nav aria-label="Profile menu" className="absolute right-0 top-full z-50 mt-2 w-60 rounded-xl border border-line bg-surface p-2 shadow-lg">
          <div className="border-b border-line px-3 pb-2 mb-1">
            <strong className="block truncate text-[13px] text-ink">{user?.name}</strong>
            <span className="block truncate text-[12px] text-muted">{user?.email}</span>
          </div>
          {LINKS.map(([label, to]) => <Link key={to} to={to} className={ITEM} onClick={() => setOpen(false)}>{label}</Link>)}
          <button type="button" className={`${ITEM} border-t border-line mt-1`} onClick={() => logout()}>Sign out</button>
        </nav>
      )}
    </div>
  );
}
