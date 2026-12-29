import React from 'react';
import { hasRequiredRole } from '../../auth/roles.js';

const DASHBOARDS = {
  'super-admin': ['SUPER_ADMIN'], admin: ['ADMIN'], hr: ['HR', 'ADMIN'],
  'it-admin': ['IT_ADMIN'], manager: ['MANAGER'], 'team-lead': ['TEAM_LEAD'], employee: ['EMPLOYEE'],
};

export function activeChatDashboard(path, user) {
  if (!user || typeof path !== 'string') return null;
  const dashboard = path.split('/')[1];
  return DASHBOARDS[dashboard] && hasRequiredRole(user.roles || [user.role], DASHBOARDS[dashboard]) ? dashboard : null;
}

export function chatIdentity(user, dashboard) {
  return JSON.stringify([user.id, user.employeeId || user.employee_id, user.organizationId || user.organization_id,
    user.tenantId || user.tenant_id, user.primaryRole || user.role, dashboard]);
}

export function safeDashboardLink(path, dashboard) {
  return typeof path === 'string' && path.startsWith(`/${dashboard}/`) && /^\/[a-z0-9/-]+$/i.test(path) && !path.includes('//');
}

// React escapes every string. Support a small Markdown subset without interpreting arbitrary HTML or URLs.
function inline(text) {
  return text.split(/(\*\*[^*\n]+\*\*)/g).map((part, index) => part.startsWith('**') && part.endsWith('**')
    ? <strong key={index}>{part.slice(2, -2)}</strong> : <React.Fragment key={index}>{part}</React.Fragment>);
}

export function SafeMarkdown({ text }) {
  const blocks = String(text ?? '').split(/\n\s*\n/);
  return blocks.map((block, i) => {
    const lines = block.split('\n');
    if (lines.every(line => /^\s*[-*]\s+/.test(line))) {
      return <ul key={i}>{lines.map((line, j) => <li key={j}>{inline(line.replace(/^\s*[-*]\s+/, ''))}</li>)}</ul>;
    }
    return <p key={i}>{lines.map((line, j) => <React.Fragment key={j}>{j > 0 && <br />}{inline(line.replace(/^#{1,3}\s+/, ''))}</React.Fragment>)}</p>;
  });
}
