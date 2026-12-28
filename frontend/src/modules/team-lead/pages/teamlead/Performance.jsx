import React from 'react';
import { useAuth } from '../../../../auth/AuthContext.jsx';
import TeamPerformance from '../../../../shared/TeamPerformance.jsx';

export function Performance() {
  const { user } = useAuth();
  return <TeamPerformance currentUserId={user?.employeeId} />;
}

export default Performance;
