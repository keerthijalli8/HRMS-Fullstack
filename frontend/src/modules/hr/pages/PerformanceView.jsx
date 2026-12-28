import React from 'react';
import { useAuth } from '../../../auth/AuthContext.jsx';
import TeamPerformance from '../../../shared/TeamPerformance.jsx';

export const PerformanceView = () => {
  const { user } = useAuth();
  return (
    <div className="hr-admin-page w-full min-w-0">
      <TeamPerformance currentUserId={user?.employeeId} />
    </div>
  );
};
