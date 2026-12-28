import React from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../../../auth/AuthContext.jsx';
import TeamPerformance from '../../../shared/TeamPerformance.jsx';

const TAB_FOR_LINK = { evaluation: 'reviews', goals: 'goals', kpis: 'kpis', feedback: 'feedback', history: 'history' };

export default function Performance() {
  const { user } = useAuth();
  const [searchParams] = useSearchParams();
  const tab = TAB_FOR_LINK[searchParams.get('tab')] || 'reviews';
  return <TeamPerformance key={tab} currentUserId={user?.employeeId} initialTab={tab} />;
}
