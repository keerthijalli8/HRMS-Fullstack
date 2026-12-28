import React from 'react';
import { useAuth } from '../../../auth/AuthContext.jsx';
import MyAttendance from '../../../shared/MyAttendance.jsx';
import MyLeave from '../../../shared/MyLeave.jsx';

export default function MyLeaveAttendance() {
  const { user } = useAuth();
  return (
    <div className="flex flex-col gap-4 w-full">
      <MyLeave currentUserId={user?.employeeId} />
      <MyAttendance currentUserId={user?.employeeId} />
    </div>
  );
}
