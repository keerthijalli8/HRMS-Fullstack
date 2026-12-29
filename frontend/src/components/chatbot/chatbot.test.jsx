import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { activeChatDashboard, chatIdentity, safeDashboardLink, SafeMarkdown } from './chatbotUtils.jsx';

describe('role-scoped chatbot', () => {
  it.each([['SUPER_ADMIN','super-admin'], ['ADMIN','admin'], ['HR','hr'], ['IT_ADMIN','it-admin'], ['MANAGER','manager'], ['TEAM_LEAD','team-lead'], ['EMPLOYEE','employee']])('supports %s', (role, dashboard) => {
    expect(activeChatDashboard(`/${dashboard}/dashboard`, { roles: [role] })).toBe(dashboard);
    expect(activeChatDashboard('/login', { roles: [role] })).toBeNull();
    expect(activeChatDashboard('/onboarding/upload', { roles: [role] })).toBeNull();
  });
  it('rejects unauthorized dashboards and isolates account/dashboard context', () => {
    const a = {id:'a', roles:['EMPLOYEE'], role:'EMPLOYEE', tenantId:'t1'};
    expect(activeChatDashboard('/super-admin/dashboard',a)).toBeNull();
    expect(activeChatDashboard('/employee/dashboard',null)).toBeNull();
    expect(chatIdentity(a,'employee')).not.toBe(chatIdentity({...a,id:'b'},'employee'));
    expect(chatIdentity(a,'employee')).not.toBe(chatIdentity({...a,tenantId:'t2'},'employee'));
    expect(chatIdentity(a,'employee')).not.toBe(chatIdentity(a,'hr'));
    expect(activeChatDashboard('/hr/dashboard',{roles:['ADMIN']})).toBe('hr');
  });
  it('allows only same-dashboard internal routes',()=>{
    expect(safeDashboardLink('/employee/tasks','employee')).toBe(true);
    for (const url of ['https://evil.test','//evil.test','javascript:alert(1)','/admin/employees','/employee//evil','/employee/../admin']) expect(safeDashboardLink(url,'employee')).toBe(false);
  });
  it('escapes hostile HTML and renders supported markdown',()=>{
    const markup = renderToStaticMarkup(<SafeMarkdown text={'**Safe**\n\n<script>alert(1)</script> <img src=x onerror=alert(1)>\n\n- Item one\n- Item two'} />);
    expect(markup).toContain('<strong>Safe</strong>');
    expect(markup).toContain('&lt;script&gt;');
    expect(markup).not.toContain('<img');
    expect(markup).toContain('<ul>');
  });
});
