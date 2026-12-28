import React from 'react';
import { useAuth } from '../../../auth/AuthContext.jsx';
import ShiftRoster from '../../../shared/ShiftRoster.jsx';

export default function Shifts() {
  const { user } = useAuth();
  return <ShiftRoster currentUserId={user?.employeeId} />;
}
