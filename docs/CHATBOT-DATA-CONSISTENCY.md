# HRMS assistant data consistency verification

## Root cause and corrected behavior

The Manager overview counts the rows returned by GET /api/v1/employees?taskAssignees=true (ManagerModuleRoutes.jsx). That endpoint uses the verified reporting team, excludes the authenticated manager, and requires both is_active = 1 and ACTIVE employment status. The original assistant used the broader employee-authorization query, which includes the authenticated manager and may include inactive employee records. The reported difference of 3 versus 4 was reproducible in a regression test before the fix.

The shared task-assignee eligibility filters now serve both the directory endpoint and the assistant. The assistant intersects them with its additional effective-permission scope. A manager's managed team and actual assigned-department records are separate measurements, with the manager included in department records only when the authorized department membership warrants it. A namesake department explicitly owned by another tenant or organization cannot establish a reporting assignment. Existing legacy departments with no tenant/organization values retain their manager-bound eligibility within the verified employee's organization.

| Measurement (reported scenario) | Dashboard before | Chatbot before | Dashboard after | Chatbot after |
| --- | ---: | ---: | ---: | ---: |
| Managed team employees | 3 | 4 | 3 | 3 |
| HRs | 0 | Not reported | 0 | 0 |
| Team Leads | 1 | Not reported | 1 | 1 |
| Staff | 2 | Not reported | 2 | 2 |
| All assigned-department records (including manager) | Separate definition | 4 conflated with team | Separate definition | 4 |
| Employee overview leave balance | 38 | 36 casual/sick/earned | 38 | 38 including 2 comp-off days |

The Manager and Employee screenshots below were captured in Chrome using the isolated consistency browser database. The screen uses a synthetic department with one manager, one team lead and two staff.

- [Manager dashboard and chatbot](chatbot-screenshots/manager-consistency.png)
- [Employee dashboard and chatbot](chatbot-screenshots/employee.png)
- [HR dashboard and chatbot](chatbot-screenshots/hr.png)

## Data definitions and reference contracts

The following reference APIs use the existing authenticated HRMS data. The assistant's queries apply its own permission and tenant restrictions, even when a historical dashboard API returns a wider list. Shared canonical status converters are used for tasks, payroll, reviews, assets and tickets. Figures are computed per request and are never taken from demo or browser caches.

| Capability | Authoritative API or business logic | Comparison definition |
| --- | --- | --- |
| Platform overview | GET /tenants, GET /platform/usage | Tenant versus organization records and their active statuses are distinct; platform usage uses its own employee-record count. |
| Subscriptions | GET /platform/organization-subscriptions, /platform/plans, /platform/subscription-requests | Stored subscription/request status; plans available for use and all stored plan records are separate. |
| Expiries | GET /platform/organization-subscriptions | Active subscriptions with recorded expiry in the next 30 company-calendar days; count records, not inferred organizations. |
| Licenses | GET /platform/licenses and Super Admin license display status | Current license state and expiry date; revoked/suspended/terminated remain their own status. |
| Billing | GET /billing/invoices, GET /platform/organization-subscriptions, dashboardMetrics.js | Invoice status/balances separate from paid active monthly subscription revenue; annual converted to monthly by dividing by 12. |
| Employees | GET /employees, ?includeInactive=true, ?taskAssignees=true | Admin/HR dashboard active filters, full directory counts including inactive, and managed-team eligibility are explicitly separate. |
| Departments | GET /departments and verified assigned departments | Organization directory including empty departments, active count and applicable scope. |
| Attendance | GET /attendance, GET /leaves, ManagerModuleRoutes.jsx and Team Lead dashboard | Company date; distinct recorded punches, separately recorded status/absence, and team approved-leave precedence. A missing punch is shown separately from a recorded absence. |
| Leave requests | GET /leaves | Authorized records and overlap with the requested dates; pending, escalated, approved, rejected and withdrawn/cancelled statuses are distinct. |
| Leave balance | GET /leaves/balances, employee Overview.jsx | Reused balance calculator. Overview total equals casual, sick, earned and comp-off; the base leave aggregate excludes comp-off. |
| Leave policy | GET /leaves/policy | Configured annual quotas including unlimited leave represented by null. |
| Payroll | GET /payroll/runs and pay_period_variants/payroll_status | Tenant's requested month; legacy unscoped runs included only through authorized associated payslips, explicit foreign ownership excluded. |
| Payslips | GET /payroll/payslips?mine=true and RELEASED_RUN_STATUSES | Own released records; no net/gross salary, bank details or other employees' payslips returned. |
| Tasks | GET /tasks and task_status | Assigned and outstanding (excluding Done/Cancelled); employee overview excludes only Done and manager past-due tile excludes Done. Both definitions are shown when relevant. |
| Approvals | GET /leaves/manager/pending, /leaves, /attendance/regularizations, /shifts/swaps and /tasks | Authorized reviewer queue excludes own manager/lead requests; leave, correction, swap and task counts separated. The overview inbox may include additional personal or broader records. |
| Performance | GET /performance, _performance_employee_ids and review_status | Authorized records and canonical review states; when a date range is given it restricts recorded creation dates. |
| Shifts | GET /shifts/assignments and get_leave_accessible_employee_ids | Most recent effective assignment as of company date or requested period end. |
| Holidays | GET /holidays | Upcoming holidays or explicitly requested date range, with permitted calendar/department scope. |
| Profile | GET /auth/me and employee profile | Authenticated employee safe work-profile fields only. |
| Recruitment | GET /recruitment/jobs and /recruitment/applicants | Tenant job postings, open/published postings, advertised open positions and application counts. |
| Onboarding | GET /onboarding/candidates | Tenant onboarding records and recorded status breakdown. |
| Offboarding | GET /offboarding | Authorized employee exit records including pending approval, cleared and exited statuses. |
| Reports | GET /reports/employee and effective report permissions | Authorized reporting categories and employee report count. |
| Organization | GET /organization | Verified organization name, status and plan. |
| Permissions | GET /permissions/me and get_effective_permissions | Enabled modules and allowed actions for the authenticated account. |
| Workflows | GET /workflows | Tenant configuration records for workflow kind. |
| Assets | GET /it/assets and asset_status | Inventory states including assigned and in-stock, with legacy aliases normalized. |
| Software | GET /it/software | Tenant software records and total/used seats. |
| Accounts | GET /employees?includeInactive=true, linked UserAccount records | IT employee directory status distinct from linked login account lock state. |
| Tickets | GET /support/tickets and ticket_status | Tenant support roles or personal/authorized subset according to effective scope; canonical support states. |
| Integrations | GET /integrations | Tenant integration connection status. |
| Add employee guidance | GET /permissions/me, employee management route | Authorized application guidance; no mutation. |
| Leave application guidance | GET /permissions/me, employee leave route | Authorized application guidance; no mutation. |
| Payslip guidance | GET /permissions/me, employee payroll route | Authorized application guidance; no mutation. |

## Security and edge cases

The regression suite verifies the original manager self-inclusion, both department and managed team measurements, inactive and exited employees, cross-department direct reports, an empty team, an empty department, an explicitly foreign namesake department, records from two organizations, different leave/attendance/task/review states, legacy payroll records and fresh results on repeated questions after database changes. It also exercises the existing cross-tenant, dashboard, role and record permission tests, payroll confidentiality, conversation isolation, prompt injection, permission revocation, read-only behavior, malformed provider output, provider failures and rate limits.

The assistant asks for a supported reporting period when an unsupported relative period is requested rather than silently using today's figures. Current configuration/statistics are current record states; historical snapshots are not inferred. The platform's invoice balance and monthly subscription revenue are different metrics. The employee overview's "Pending Tasks" includes cancelled records while genuine outstanding tasks do not. The manager overview can include personal/broader inbox items; the assistant cannot expose records beyond its verified reviewer scope.

The external Gemini provider remains disabled for organizational data by default. Mocked Gemini validation is part of the security suite. Live Gemini activation and staging RLS validation still require approvals and credentials. No production database or production frontend was used.

## Executed comparison matrix

The values below are from the isolated synthetic SQLite and PostgreSQL fixtures, not production statistics. The browser section uses the separate local synthetic running application and compares the chatbot response with the corresponding dashboard API and, where applicable, its displayed KPI.

### API consistency (SQLite and PostgreSQL, identical results)

| Dashboard | Question / metric | Dashboard API or expected value | Chatbot value | Expected scope | Result |
| --- | --- | --- | --- | --- | --- |
| super-admin | registered organizations (Tenants) | 2 | 2 | platform tenant records | PASS |
| super-admin | active organizations (Active tenants) | 2 | 2 | active tenants | PASS |
| super-admin | subscription status (Subscriptions) | 1 | 1 | platform subscriptions | PASS |
| super-admin | subscription requests (Pending requests) | 1 | 1 | platform pending registration requests | PASS |
| super-admin | expiring subscriptions (Expiring subscriptions) | 1 | 1 | active subscriptions expiring within 30 days | PASS |
| super-admin | active licenses (Licenses) | 1 | 1 | platform license records | PASS |
| super-admin | active licenses (Active) | 1 | 1 | current active licenses | PASS |
| super-admin | billing (Total) | 1 | 1 | platform invoices | PASS |
| super-admin | platform revenue (Monthly paid subscription revenue (INR)) | 100.0 | 100.0 | paid active subscriptions, annual divided by 12 | PASS |
| super-admin | platform usage (All platform employee records) | 13 | 13 | all platform employee records | PASS |
| admin | employee count (Employees) | 8 | 8 | active dashboard directory | PASS |
| admin | employee count (All employee records) | 9 | 9 | tenant directory including inactive | PASS |
| hr | employee count (Employees) | 8 | 8 | active dashboard directory | PASS |
| hr | employee count (All employee records) | 9 | 9 | tenant directory including inactive | PASS |
| admin | department count (Departments) | 3 | 3 | tenant configured departments including empty | PASS |
| admin | department count (Active departments) | 3 | 3 | active departments | PASS |
| admin | attendance today (Employees recorded present) | 3 | 3 | authorized check-ins on company date | PASS |
| hr | attendance today (Employees recorded present) | 3 | 3 | authorized check-ins on company date | PASS |
| manager | attendance today (Employees recorded present) | 1 | 1 | authorized check-ins on company date | PASS |
| team-lead | attendance today (Employees recorded present) | 1 | 1 | authorized check-ins on company date | PASS |
| employee | attendance today (Employees recorded present) | 1 | 1 | authorized check-ins on company date | PASS |
| admin | pending leave requests (Pending) | 2 | 2 | pending authorized leave records | PASS |
| hr | pending leave requests (Pending) | 2 | 2 | pending authorized leave records | PASS |
| employee | pending leave requests (Pending) | 1 | 1 | pending authorized leave records | PASS |
| manager | How many employees are in my department? (Employees) | 3 | 3 | eligible managed team excluding self | PASS |
| manager | pending team leave requests (Pending) | 1 | 1 | managed team pending leaves | PASS |
| manager | pending team tasks (Outstanding) | 1 | 1 | managed team outstanding tasks | PASS |
| team-lead | How many team members can I view? (Employees) | 1 | 1 | eligible managed team excluding self | PASS |
| team-lead | pending team leave requests (Pending) | 1 | 1 | managed team pending leaves | PASS |
| team-lead | pending team tasks (Outstanding) | 1 | 1 | managed team outstanding tasks | PASS |
| manager | pending approvals (Pending leave requests) | 1 | 1 | manager reviewer queue excluding self | PASS |
| hr | performance status (Total) | 1 | 1 | authorized performance reviews | PASS |
| hr | performance status (Completed) | 1 | 1 | canonical review status | PASS |
| employee | performance status (Total) | 1 | 1 | authorized performance reviews | PASS |
| employee | performance status (Completed) | 1 | 1 | canonical review status | PASS |
| employee | my leave balance (Overview leave balance) | 38.0 | 38.0 | own casual/sick/earned and comp-off | PASS |
| employee | leave policy | [('Casual Leave', 12.0), ('Comp-off', 2.0), ('Earned Leave', 15.0), ('Maternity Leave', 182.0), ('Paternity Leave', 15.0), ('Sick Leave', 10.0), ('Unpaid Leave (LOP)', None)] | [('Casual Leave', 12.0), ('Comp-off', 2.0), ('Earned Leave', 15.0), ('Maternity Leave', 182.0), ('Paternity Leave', 15.0), ('Sick Leave', 10.0), ('Unpaid Leave (LOP)', None)] | configured annual quotas | PASS |
| admin | payroll status this month (Total) | 2 | 2 | tenant runs in the current pay period | PASS |
| hr | payroll status this month (Total) | 2 | 2 | tenant runs in the current pay period | PASS |
| employee | my payslips (Released payslips) | 2 | 2 | own released payslips | PASS |
| employee | my tasks (Outstanding) | 1 | 1 | own canonical outstanding tasks | PASS |
| employee | my tasks (Overview pending-task count) | 2 | 2 | employee overview excludes only Done | PASS |
| employee | my leave requests (Pending or escalated) | 2 | 2 | employee pending-review count | PASS |
| employee | my shift schedule | [['Day shift', 1]] | [['Day shift', 1]] | latest effective own assignment | PASS |
| employee | upcoming holidays (Upcoming holidays) | 1 | 1 | own permitted upcoming calendar | PASS |
| employee | holidays yesterday (Holiday records) | 1 | 1 | authorized calendar for requested date | PASS |
| employee | my profile (Name) | Synthetic employee | Synthetic employee | authenticated profile | PASS |
| hr | job openings and applicants (Job postings) | 1 | 1 | tenant recruitment postings | PASS |
| hr | job openings and applicants (Advertised open positions) | 3 | 3 | positions in open postings | PASS |
| hr | job openings and applicants (Applications) | 1 | 1 | tenant applicant records | PASS |
| hr | onboarding status (Total) | 1 | 1 | tenant onboarding records | PASS |
| hr | offboarding status (Total) | 1 | 1 | tenant employee exits | PASS |
| hr | offboarding status (Pending Approval) | 1 | 1 | pending exit approvals | PASS |
| hr | available reports (Employee records) | 9 | 9 | authorized employee report | PASS |
| admin | organization profile (Organization) | Alpha | Alpha | authenticated organization | PASS |
| admin | my permissions (Enabled modules) | 16 | 16 | effective own permissions | PASS |
| it-admin | my permissions (Enabled modules) | 8 | 8 | effective own permissions | PASS |
| admin | approval workflows (Workflow records) | 1 | 1 | tenant approval workflow records | PASS |
| it-admin | IT assets (Assigned) | 1 | 1 | tenant assigned assets | PASS |
| it-admin | IT assets (In Stock) | 1 | 1 | tenant available assets | PASS |
| it-admin | software seat utilization (Used seats) | 3 | 3 | tenant software seats | PASS |
| it-admin | locked accounts (Directory records) | 9 | 9 | IT account directory including active/inactive | PASS |
| it-admin | locked accounts (Locked accounts) | 1 | 1 | linked login accounts locked in isolated DB | PASS |
| it-admin | pending support tickets (Open) | 1 | 1 | tenant normalized support statuses | PASS |
| manager | support tickets (Total) | 2 | 2 | authorized tenant support queue | PASS |
| it-admin | connected integrations (Total) | 1 | 1 | tenant integrations | PASS |
| hr | how do I add a new employee | ['/hr/employee-management'] | ['/hr/employee-management'] | authorized application guidance route | PASS |
| employee | how do I apply for leave | ['/employee/leave'] | ['/employee/leave'] | authorized application guidance route | PASS |
| employee | how do I download my payslips | ['/employee/finance/payroll'] | ['/employee/finance/payroll'] | authorized application guidance route | PASS |

### Chrome dashboard and API checks

| Dashboard | Question / metric | Dashboard API or expected value | Chatbot value | Expected scope | Result |
| --- | --- | --- | --- | --- | --- |
| super-admin | How many active organizations are registered? (Active tenants) | 1 | 1 | platform active tenants | PASS |
| admin | How many employees are in my organization? (Employees) | 17 | 17 | active overview directory | PASS |
| hr | How many employees are present today? (Employees recorded present) | 1 | 1 | authorized organization check-ins | PASS |
| it-admin | How many IT assets are assigned? (Assigned) | 1 | 1 | organization assigned assets | PASS |
| manager | How many employees are in my department? (Employees) | 3 | 3 | managed team directory excluding self | PASS |
| manager | How many employees are in my department? (HRs) | 0 | 0 | managed directory HRs | PASS |
| manager | How many employees are in my department? (Team Leads) | 1 | 1 | managed directory leads | PASS |
| manager | How many employees are in my department? (Staff) | 2 | 2 | managed directory remaining staff | PASS |
| team-lead | How many team members can I view? (Employees) | 2 | 2 | assigned subordinate team members | PASS |
| employee | What is my remaining leave balance? (Overview leave balance) | 38 | 38 | personal leave including comp-off | PASS |

## Final test summary

| Test | Executed result |
| --- | --- |
| Full backend regression suite, final feature | 197 passed, 0 failed, 1 skipped |
| Updated chatbot SQLite suite | 21 passed, 0 failed |
| Updated chatbot PostgreSQL suite | 21 passed, 0 failed |
| API/business-rule comparisons | 69 passed on each database, covering all 34 capabilities |
| Existing manager leave/task/project/meeting/performance regression subset | 10 passed |
| Previously inherited Phase 21 cases, separately initialized isolated DB | 4 passed |
| Frontend Vitest | 29 passed |
| Existing frontend script suites | All five passed |
| Vite production build | Passed (existing large-chunk warning) |
| Chrome tests | 7 passed; 10 dashboard/API parity checks passed |

The preceding PR's four inherited full-suite initialization failures did not recur in the final local run; all four also passed independently with an initialized isolated fixture. During this audit a restrictive department-ownership change temporarily broke legacy null-tenant department fixtures. Compatibility was corrected, preserving the existing workflows and ensuring explicitly foreign departments are not treated as assigned. All subsequent manager regressions and final full-suite tests passed. No database migration, API contract change, production deployment or merge is required for this correction.
