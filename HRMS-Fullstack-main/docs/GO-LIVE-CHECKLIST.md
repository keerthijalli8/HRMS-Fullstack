# HRMS go-live checklist

> Upgrading to v11: first do the four steps at the top of `docs/V11-CHANGES.md`. The text below was written for v8 to v10 and still applies.

This build fits your existing **hrms_db** (the 76-table schema you shared). It leaves your tables and data as they are.

## Part 1: Done and tested in this build

**Checked against your database schema**
- Every one of the app's 60 tables now uses the same schema as hrms_db (core, workforce, payroll, operations, talent, it_assets, platform). Before this, 24 tables were looked up in the wrong schema.
- Every column the app uses exists in your tables.
- Test run: your schema was loaded into an empty PostgreSQL database (with only the `pg_attver` lines removed) and the backend was started against it. It found every table, needed no changes, and every screen in all 7 roles loaded with no failed calls.
- On start the backend only *adds* things that are missing. It never drops or rewrites anything. If its login has no rights to change structure, it skips that step and still starts, as long as every table is there.
- Demo accounts and sample data are **never** written to PostgreSQL unless you set `SEED_DEMO_DATA=true`. Even then, nothing is added if the database already has employees.

**Payroll (works like Zoho Payroll)**
- Pay run steps: Draft → Submit for approval → Approve → Lock → Record payment. Only Admin can unlock, and must give a reason.
- Maker-checker: the person who submits a pay run can't approve it (`PAYROLL_SEPARATE_APPROVER`).
- A pay run can't be marked Paid while an earlier month is still unpaid.
- **Bank file export** (Excel or CSV) after lock: account number, IFSC, bank, NEFT/RTGS mode (RTGS from ₹2 lakh), and a separate sheet listing employees with missing bank details. Each download is recorded in the audit log.
- **Payroll register** (Excel or CSV) at any step, and an **accounting journal** (Excel/CSV/JSON) from approval onward. The journal always balances: salary expense on one side; salaries payable, PF, PT, TDS and other deductions on the other.
- No bank integration (as you asked). The export is the file you send to the bank.

**Production safety**
- `APP_ENV=production` refuses SQLite and the default JWT secret, and turns off the public API docs.
- When the database is down, the health check returns 503 and hides connection details.
- First admin for an empty database: set `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` (10+ characters). The account is created once.
- Forgot password (email code, 10-minute expiry, rate limited) and sign-out from all devices after reset.
- Removed a real person's name, email and password from the demo seed.
- Employees can only save their own dashboard settings, not shared company ones.
- Face login is hidden (`VITE_FACE_ENABLED=false`). Sign-in is email and password.

**Fixed screens and data**
- HR Reports (all 7 categories) now show live figures from the database.
- The audit log shows your organization's real events instead of samples.
- Company name, statutory numbers, offices and work-mode settings come from your organization record, not sample values.
- The new-employee form saves every field it shows (including bank details). Work email is required, and a failed save shows a message.
- Sample people were removed from the profile, benefits, payroll, search, manager leave, manager task workload, IT helpdesk technicians and IT active sessions.
- A Team Lead can now open their own payslips.
- The Super Admin billing page no longer breaks.

**Tests**: 126 backend tests pass (1 skipped). 37 frontend tests pass, and the production build succeeds.

## Part 2: For you or your DB team

Run `docs/db/01_readonly_checks.sql` in pgAdmin first. It changes nothing and answers points 1 to 4.

1. **Row-level security policies.** RLS is enabled and forced on your tables, but the schema file has no policies (an ERD export often leaves them out). If check 1 shows 0 policies on a table, the app will see no rows in that table. Please confirm the policies exist. My test used a superuser, which bypasses RLS, so I could not test your policies.
2. **Signed tenant context.** The backend signs each request's tenant context. `TENANT_CONTEXT_HMAC_SECRET` in `backend/.env` must match the secret behind `security.tenant_context_secret` in hrms_db (check 2).
3. **App login rights.** The backend's login needs SELECT, INSERT, UPDATE and DELETE on the seven schemas, plus USAGE on them (check 4). It does not need to own the tables.
4. **Optional indexes.** If the backend's login can't change structure, run `docs/db/02_optional_additions.sql` once. It only adds one constraint and one index. The constraint will fail if two active suspensions for the same employee already overlap; fix that row first.
5. **The `SET (pg_attver=...)` lines** in the exported file are not valid in standard PostgreSQL. Strip them if you ever run that file again. The script also needs a unique index on `core.employees (id, organization_id)` before the `wfh_requests` foreign key. Your live database must already have one, because the export leaves indexes out.
6. **Tables the app doesn't use.** These are kept, not dropped: core.alembic_version, core.challenge_tokens, core.face_attempt_log, core.face_consent, core.face_embeddings, core.hr_notifications, core.login_audit, core.otp_codes, core.v_secret, operations.dashboard_event_rules, operations.dashboard_state_scoped, operations.hrms_sync_deployment_backup, operations.hrms_it_inventory_migration_objects, workforce.hr_departments_wfh_migration_objects, workforce.wfh_requests, security.tenant_context_secret. The three with "backup" or "migration" in the name look like leftovers; your team can decide whether to keep them.
7. **Demo and test accounts.** Check 5 lists any `@company.in` demo users and the old personal test account. Delete them, or change their passwords, before go-live.
8. **Email (SMTP).** Fill in `SMTP_*` in `backend/.env` so forgot-password codes and offer letters can be sent.
9. **Hosting.** Use HTTPS. Serve `frontend/dist` and route `/api` to the backend on the same domain. Set `APP_ENV=production`, a long random `JWT_SECRET`, `DATABASE_URL` and `CORS_ORIGINS`.
10. **Bank details.** Each employee needs account number, IFSC, bank name and account holder in their profile. Otherwise they appear on the "missing bank details" sheet of the bank file.

## Super Admin and companies (updated 26 Dec)

**How it works now.** Technomold runs the platform as the **Super Admin**, the way Zoho runs its own products. Every other company you add is a separate **tenant**, with its own admin, staff, data and name. An existing tenant (such as the Technomold company already in hrms_db) keeps working as it is.

**Super Admin steps, all done in the Super Admin portal:** sign in → **Plans**: create a plan → **Tenant Management → Add Tenant** (company details, admin email and password) → **Company Activation** tab → **Review Application → Approve & Activate**. The company admin can then sign in and add HR and staff.

**Fixed and tested** (as the non-superuser `hrms_app` login, with your live functions and policies loaded, and two test companies):
- Creating a tenant no longer fails with "Tenant or tenant admin details already exist".
- Approve, reject, reopen and reactivate now save on the server, not only in the browser. The review window was missing its **Approve & Activate** and **Reject** buttons, and the **Company Activation** tab was missing; both are added.
- Each company sees only its own employees, its own name (or its own logo, once uploaded), never Technomold's. A company admin can't read or edit another company's employee (the server answers "not found").
- A company admin with the TENANT_ADMIN role can now add employees. Before, they were refused.
- Under your row-level security rules, adding departments, announcements and holidays failed. Departments now save their company, and company-wide notifications use the value your rules accept.
- When the rules refuse a change, the app now says so plainly instead of "Something went wrong".
- **Signing key:** one setting (`TENANT_CONTEXT_SECRET`) is enough. It accepts `hex:<key>`, `\x<key>` or plain hex. Your current .env with both settings still works. On start the backend says when the key is missing or doesn't match, and warns when this computer's clock is more than 30 seconds off from the database's (your rules accept a signed request for 60 seconds only).
- A `DATABASE_URL` pointing to another machine is now always used. Before, development mode quietly switched to an empty local database.

**For your database admin (postgres login), in this order:**
1. `docs/db/03_super_admin_rls_addon.sql`: **required** for the Super Admin to sign in and create companies. It is one file, additive and safe to run again. It shows the Super Admin accounts first, adds two functions and 16 Super-Admin-only policies, then checks the result. Your existing 49 policies are untouched. In pgAdmin the result of the last check appears under **Messages**, one line per Super Admin account. If an account shows "NOT recognised", its role must be SUPER_ADMIN in both core.users and core.employees.
2. `docs/db/04_optional_department_names_per_company.sql`: optional but recommended. Today a department name such as "Engineering" can exist in only one company in the whole database.
3. Put the key from `security.tenant_context_secret` in `backend/.env` as `TENANT_CONTEXT_SECRET=hex:<key>`.

**Known limits:**
- A company buying or renewing its own subscription from inside its portal will still be refused by your rules: `platform.company_licenses` lets companies read their license but not write it. Licenses issued and activated by the Super Admin work. Tell me if companies should be able to renew on their own, and I'll prepare that rule.
- Your rules show announcements to staff only once they are **Published**. Drafts and scheduled ones can't be listed by anyone, including the person who wrote them. If HR should see drafts, that rule needs a small change.

## Mobile app (added 26 Dec)

The phone app is now in `mobile_app/`, in the same project folder, on the same backend and database as the dashboards. Setup steps for Windows (emulator, real phone on the same Wi-Fi, APK) are in `mobile_app/README.md`. To let a phone reach the backend, start it with `start_backend_for_phone.bat`.

**Roles:** Admin gets the Admin side. HR, Manager, Team Lead, IT Admin and Employee get the Employee side. The Super Admin is told to use the web portal. Sign-in is email (or employee ID) and password; face recognition is off. The seven web dashboards are unchanged and separate.

**Every screen is connected; nothing is sample data:** sign-in and session, home (today's status, check-in/out, leave balance, holidays, announcements, notifications), attendance (check-in/out with GPS, breaks, 30-day history, correction requests), leave (balances, apply, withdraw, holidays, team approvals for HR and Managers), payslips (list, breakdown, the server's PDF), documents (list and open), help desk tickets, profile (phone, password, sign out). Admin side: live board of who is in, today's activity, employee directory and profile, app module switches, role change, suspend/end suspension of check-in, sign out of all devices, leave and correction approvals, announcements, audit log.

**Not connected, and why:**
- *Device registration / "reset device"* (in the old prototype): the backend has no registered-device record, so it was removed.
- *Live GPS tracking of other people* (old prototype): the backend stores the position at check-in and check-out only, which the Admin side shows; there is no continuous tracking.
- *Per-role capability switches* (old "Access" tab): roles and permissions are managed in the web Role Management and Permissions pages; the app follows them.
- *Document upload*: done in the web portal; the app lists and opens documents.
- *Face login*: off, as asked.

**Tested here** (backend as the non-superuser `hrms_app` login with your live functions and policies loaded, app built for the browser and driven like a phone, two companies): sign-in for all 7 roles; a check-in from the app appears on the Admin dashboard and the Admin side of the app; leave applied in the app is approved by HR in the app and shows as approved on the dashboard; leave approved on the Admin dashboard shows as approved in the app with the comment; admin module switches turn the module off on the employee's phone; "sign out of all devices" ends the open session; Globex's admin sees none of Acme's data; the payslip PDF downloads and the net pay matches the dashboard and the PDF.
**Not tested here:** an iOS build (needs a Mac), and a physical phone (only the browser build and Android project were checked). GPS on a real phone and the Windows firewall step are covered in the README.

**Bugs fixed while testing (they affected the dashboards too):**
- Admin dashboard > Leave Requests: **Approve, Reject and Delete did nothing** (a missing import made the click fail silently). The same missing import broke actions on the Admin Payroll page and the Manager Projects and Announcements pages. All fixed; a failed save now shows a message instead of pretending it worked.
- Employee dashboard > Payroll showed **"Lokesh Kumar", "Grade L3", "10 Payslips"** and other sample text, and showed gross pay as net pay. It now shows the signed-in person and the payroll's real amounts. Its Full & Final Settlement tab crashed; fixed.
- Two more crashes: the HR attendance day drawer (edited records) and the biometric exemption path.
- Employees could see a payslip before payroll was approved. Now they see it once the pay run is Approved, Locked or Paid, and the payslip status follows the pay run.
- IT Admin users could not see **their own** payslips. Fixed (they still can't see anyone else's).
- An employee could turn their own app modules back on through their profile. Blocked.
- The Admin Leave list showed "Not provided" as the applied date. Fixed.
- Running the backend tests left thousands of junk `file:hrms_...` files in the project folder. Fixed and removed.

## Not in this build
- The integration with your other system will come after this build is signed off.
