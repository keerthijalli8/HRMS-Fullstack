import React from 'react';
import { useAuth } from '../../../auth/AuthContext.jsx';
import SharedAnnouncements from '../../../shared/Announcements.jsx';

export default function Announcements() {
  const { user } = useAuth();
  return <SharedAnnouncements currentUserId={user?.employeeId} teamOnly />;
}
