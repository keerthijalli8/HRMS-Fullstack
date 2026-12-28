import React, { createContext, useContext, useMemo } from 'react';
import { useAuth } from '../../../auth/AuthContext.jsx';

function resolveHrSystemRole(authUser) {
  const roles = Array.isArray(authUser?.roles) ? authUser.roles : [];
  if (roles.includes('ADMIN')) return 'Admin';
  if (roles.includes('HR')) return 'HR';
  return String(authUser?.systemRole || authUser?.role || '').toUpperCase().includes('ADMIN') ? 'Admin' : 'HR';
}

const ProfileContext = createContext(null);

/** The signed-in person as the HR pages expect it. Everything comes from the server session. */
export const ProfileProvider = ({ children }) => {
  const { user, logout, updateProfile } = useAuth();

  const value = useMemo(() => {
    const parts = String(user?.name || '').trim().split(/\s+/).filter(Boolean);
    const profile = {
      ...(user || {}),
      firstName: user?.firstName || parts[0] || '',
      lastName: user?.lastName || parts.slice(1).join(' '),
      name: user?.name || 'HR',
      email: user?.email || '',
      mobile: user?.phone || '',
      location: user?.profile?.location || '',
      joiningDate: user?.joiningDate || '',
      employeeId: user?.employeeId || user?.employee_id || '',
      companyId: user?.companyId || user?.company_id || '',
      companyName: user?.companyName || user?.company_name || '',
      dept: user?.department || user?.dept || '',
      role: user?.designation || user?.role || 'HR',
      systemRole: resolveHrSystemRole(user),
      roles: user?.roles || ['HR'],
      avatarUrl: user?.avatarUrl || null,
      accessStatus: 'active',
    };
    return { profile, currentUser: profile, updateProfile, logout };
  }, [user, logout, updateProfile]);

  return <ProfileContext.Provider value={value}>{children}</ProfileContext.Provider>;
};

export const useProfile = () => {
  const context = useContext(ProfileContext);
  if (!context) {
    throw new Error("useProfile must be used within a ProfileProvider");
  }
  return context;
};
