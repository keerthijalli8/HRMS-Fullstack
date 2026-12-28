# HRMS v11: what changed since v10

v11 fixes the 97 gaps and field mismatches from the comparison report, plus the ones found while testing every screen. The mobile app (`mobile_app/`) and its API are unchanged.

## Do this once when upgrading an existing PostgreSQL database

1. Back up the database.
2. As `postgres`, run `docs/db/05_v11_updates.sql`. It deletes copied sign-in tokens and makes shift codes unique per company instead of across all companies.
3. Put a new long random `JWT_SECRET` in `backend/.env`. Everyone signs in again once.
4. Start the backend with **one worker process**. Live updates are kept in the memory of that process.

The local SQLite database needs no steps. Delete `backend/data/hrms_dashboards.sqlite` only if you want fresh demo data.

## How the dashboards stay connected

- Every list is loaded from the server, and every save goes to the server. The browser no longer holds the only copy of a record.
- After any successful change the server tells every open page of that company which topics changed (`backend/app/core/live_sync.py`). Only the pages that show those topics load again, without a browser refresh. Typical delay is under 2 seconds.
- A page that lost its connection, or a server restart, catches up by itself.
- A refused save shows a message, and the page goes back to the saved values.

## Shared rules in one place

| Rule | File |
|---|---|
| Status words, dates, pay period and profile field names | `backend/app/services/field_rules.py` |
| Which settings the company shares, and who may read or change them | `backend/app/services/shared_state.py` |
| Which pages refresh after which change | `backend/app/core/live_sync.py` and `frontend/src/services/liveSync.js` |
| Refresh a page on a change | `frontend/src/hooks/useLiveData.js` |

## Main changes by dashboard

- **Super Admin**: subscription requests page; activation, plans and tenants saved on the server; usage shows "Not measured" where nothing is measured.
- **Admin**: employees, attendance, leave, payroll and performance come from the server; the department hierarchy uses the real reporting lines; roles and permissions are the real ones.
- **IT Admin**: creating, editing, suspending and removing an account now changes the real account; job title and access role are separate; tickets show the full conversation.
- **HR**: roster, shift swaps, tasks, departments, attendance corrections and payroll reach the people they are about; employee details show real leave, attendance and documents.
- **Manager and Team Lead**: only their own team; real balances, performance and tasks; leave, corrections and timesheets go to the right approver.
- **Employee**: profile, settings, feedback, swaps and corrections are saved on the server; payslips appear once the pay run is approved.

## Known limits

- Row-level security: v11 was tested on PostgreSQL 16 with its own tables, not again with your live policies. Test on a copy of hrms_db before go-live.
- Your announcement policy shows only **Published** announcements, so drafts and scheduled ones cannot be listed by anyone.
- A company can request a plan, but only the Super Admin can activate or renew it.
- Late minutes on the server use the company's default start time when a person has no shift.
- The payslip signatory name and company address on the printed payslip are fixed in `manager/utils/payslipPdfGenerator.js` and `employee/pages/PayrollPage.jsx`. Change them there for another company.
- Two-step sign-in is not part of this version, and Face Login stays switched off.

## Tests

153 backend tests (1 skipped) and 24 frontend tests pass, and the production build succeeds. In a browser, about 130 pages were opened and about 1,000 buttons and tabs clicked in all seven roles. More than 60 changes were made in one dashboard while the other dashboards were open, and each one appeared there without a refresh, on SQLite and on PostgreSQL.
