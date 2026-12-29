# Role-aware HRMS assistant

## Architecture

The seven web dashboards share the React `DashboardChatbot` component mounted under the existing router and authentication providers. It detects the active dashboard, requests authorized suggestions, and displays messages, statistics, tables, sources and internal navigation links. Chats are held in browser memory, with controls to minimize, close, copy and start a new conversation. No browser storage is used for chat history.

The FastAPI chatbot router uses the existing JWT authentication dependency and SQLAlchemy session. The `Access` service verifies the platform role or tenant and organization binding, active account, effective module/action permissions and employee scope. A local natural-language intent recognizer (or optionally an approved Gemini classifier) selects a typed, allowlisted capability. Each capability resolves the latest authorized database records or curated in-app guidance. Numeric calculations are deterministic SQLAlchemy/Python operations. The response is constructed by the HRMS backend.

The local assistant supports realistic phrasing variants, the date ranges today, yesterday, this month and last month, and follow-up requests such as "What about last month?". A signed, twenty-minute context token contains the last intent, period and scope and is bound to the authenticated account, tenant, role, dashboard and token version. It contains no chat transcript or HRMS records.

## Dashboard coverage

All capabilities remain subject to the user's effective permissions and permitted data scope.

| Dashboard | Supported capabilities and example questions |
| --- | --- |
| Super Admin | Organizations and tenants, active/inactive organizations, subscription plans/requests, upcoming expiries, licensing and billing. "Which organizations have expiring subscriptions?" |
| Organization Admin | Employees, departments, attendance, leaves and approvals, payroll status, performance, organization profile, permission summaries, workflows and reports. "How many active employees are in my organization?" |
| HR | Employees, recruitment, onboarding/offboarding, attendance and shifts, leaves, configured leave policies, payroll run status, performance, holidays, reports and workflow guidance. "What is the status of this month's payroll?" |
| IT Admin | IT assets, locked employee accounts, permission summaries, software seats, support tickets and configured integrations. "How many employee accounts are locked?" |
| Manager | Assigned departments and direct reports, attendance, leave and approvals, tasks, performance, shifts and reports. "How many employees are in my department?" |
| Team Lead | Assigned teams, attendance, leave/approvals, task and performance status. "What tasks are pending for my team?" |
| Employee | Own attendance, leave balances and requests, released payslips, assigned tasks, shifts, holidays, personal performance and work profile. "What is my remaining leave balance?" |

Responses use the existing database schema and HRMS application policies. The assistant can also give verified guidance for adding employees, applying for leave and opening payslips. Unsupported or ambiguous questions produce a clarification or a suggestion. No schema change or migration is required.

## API

Both endpoints require the existing HRMS bearer access token under the `/api/v1` prefix.

| Method | Path | Use |
| --- | --- | --- |
| GET | `/chatbot/context?dashboard=employee` | Enablement, dashboard welcome, allowed suggestions and external provider availability |
| POST | `/chatbot/chat` | Read-only question, optional signed follow-up token, answer, statistics/table, source labels and navigation |

Example JSON for a personal question:

```json
{
  "dashboard": "employee",
  "message": "What is my remaining leave balance?"
}
```

Send the preceding response's `context_token` with a follow-up. Use the new-conversation control to discard it. Requests cannot specify a raw tenant, role, employee ID, SQL expression, arbitrary date filter or tool parameters. The backend returns HTTP 401/403 for authentication/authorization failures, 422 for invalid request bodies, 429 when rate-limited and 503 when disabled or when authorized data cannot be retrieved.

## Configuration and setup

Follow the repository's standard README setup. The assistant is enabled with the local provider by default. The configuration below belongs in the backend environment (never in the frontend):

| Setting | Default | Purpose |
| --- | --- | --- |
| `CHATBOT_ENABLED` | `true` | Enable the shared assistant |
| `CHATBOT_PROVIDER` | `local` | Use local intent classification or opt into `gemini` |
| `CHATBOT_EXTERNAL_AI_APPROVED` | `false` | Deployment-wide external processing opt-in |
| `CHATBOT_EXTERNAL_AI_TENANTS` | Empty | Comma-separated verified tenant IDs approved for Gemini |
| `CHATBOT_EXTERNAL_AI_PLATFORM_APPROVED` | `false` | Separate approval for Super Admin platform requests |
| `GEMINI_API_KEY` | Empty | Server-only Gemini key, configured in the secret store |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Google Gemini model |
| `CHATBOT_REQUEST_TIMEOUT` | `8` | Provider and PostgreSQL statement timeout in seconds |
| `CHATBOT_RATE_LIMIT` | `15` | Chat requests per authenticated account per minute per worker |

For external intent classification, obtain documented organizational approval first, configure the deployment opt-in, allow only approved tenant IDs and/or platform requests, and supply the server-side key. Configure `CHATBOT_PROVIDER=gemini` and restart the backend. Unapproved tenants continue using the local classifier. When the provider is unavailable or supplies invalid arguments, the local assistant still works and the UI displays an availability notice to approved users.

Gemini uses Google's [function calling API](https://ai.google.dev/gemini-api/docs/function-calling). The provider sees only allowlisted, normalized HRMS vocabulary, a permitted tool list and the prior tool name when relevant. It does not receive raw chat text, tenant identifiers, employee identifiers, retrieved records or results. The generated function arguments are strictly validated against the available role capabilities. The backend composes the answer using live authorized data and never executes generated SQL. The provider interface can be implemented independently of the database and UI.

## Authorization and data protection

- Validate the dashboard against the authenticated role, including the legacy HR role mapping used by the existing project. Require the verified platform administrator identity for the Super Admin dashboard.
- Recheck active employee and account status, token version, tenant/organization binding, license and effective module/action permissions before executing each retrieval. The tenant record and organization must be uniquely bound and active.
- Intersect role, effective scope and requested scope. Employees see their own records, managers and leads only see authorized assigned departments or teams, and custom department restrictions further narrow queries. Organization-wide tools require organization-wide permission.
- Payroll run summaries require payroll authorization, and personal payslip results are restricted to the authenticated employee and released runs. Credentials, bank details, government IDs and other confidential values are never included in responses.
- A fixed capability registry, strict request/function schemas, no arbitrary SQL, no model data access, safe rendered text, question length and rate limits, and a bounded provider timeout protect the read path.
- PostgreSQL chatbot transactions are read-only, with a statement timeout. The POST endpoint suppresses the existing mutation-driven live-sync event. The chatbot has no database write handlers or persistent transcript storage.
- Provider calls are disabled without documented deployment and tenant or platform approval, have bounded concurrency, and use a fixed Google API host. Exceptions returned to the client do not expose provider credentials or details.

## Verification

The latest [data consistency verification](CHATBOT-DATA-CONSISTENCY.md) records the Manager correction, all 34 capability reference contracts, the SQLite/PostgreSQL and browser comparison matrices, and updated screenshots. The initial feature verification below is retained as historical context.

The automated backend tests exercise authenticated access for all seven roles, live fixture counts, tenant/employee/department/team restrictions, payroll privacy, permission revocation, wrong dashboard and forged context, empty results, prompt injection, read-only behavior, provider opt-in and redaction, invalid function responses, timeout and rate limits, and smoke coverage of all registered capabilities. The same chatbot tests run against SQLite and a dedicated disposable local PostgreSQL test database.

Recorded verification on the feature branch:

| Check | Result |
| --- | --- |
| Upstream baseline backend suite | 172 passed, 4 failed, 1 skipped |
| Feature backend suite | 190 passed, 4 inherited failures, 1 skipped |
| Inherited Phase 21 cases with database initialized separately | 4 passed |
| Chatbot API tests | 18 passed on SQLite; 18 passed on PostgreSQL |
| Frontend Vitest | 29 passed |
| Frontend script suites | All five scripts passed |
| Production Vite build | Passed (existing bundle-size warning) |
| Chrome browser tests | 7 passed, covering all seven dashboards |

The four full-suite failures are the pre-existing Phase 21 tests that assume initialized application tables. They fail before the chatbot implementation as well and pass when the isolated database is initialized and seeded. No production data or external AI was used.

From the repository root:

```powershell
$env:PYTHONPATH = (Join-Path (Get-Location) 'backend')
& (Join-Path (Get-Location) 'backend/.venv/Scripts/python.exe') -m pytest -q backend/tests/test_chatbot.py
```

For PostgreSQL coverage set `HRMS_CHATBOT_TEST_POSTGRES_URL` to an isolated loopback-only test PostgreSQL server with permission to create temporary test databases. Do not point it at production or shared development databases. The fixture creates and removes its own test databases.

From `frontend/`, run `npm test`, `npm run test:scripts` and `npm run build`. The browser suite uses a locally running app and a JSON file outside version control containing seven synthetic role accounts. Set `E2E_BASE_URL`, `E2E_CHATBOT_ACCOUNTS_FILE` and optionally `E2E_CHROMIUM_PATH`, then run `npx playwright test e2e/chatbot.spec.js`. See the test for the account-file shape. Screenshots are generated in the ignored Playwright test output.

The following browser captures use only the seeded synthetic test data: [HR dashboard](chatbot-screenshots/hr.png), [Employee dashboard](chatbot-screenshots/employee.png). All seven role-specific captures are also produced by the browser test suite.

## Known limits

- The local recognizer covers the named tools, supported wording and relative dates. It cannot answer arbitrary questions about uploaded documents or arbitrary personnel records. It does not perform actions or impersonate other users.
- Leave policy responses use the configured quotas; workflow guidance uses curated, versioned application knowledge. Unavailable HR policy documents and external source data cannot be retrieved by the current application.
- External Gemini was tested through mocks without sending any live user or organizational data. Live provider testing requires approved credentials and explicit tenant/platform approval. Production PostgreSQL RLS policies and representative tenant role configurations must also be validated in the deployment's staging environment.
- Rate limits and provider concurrency are per API process. A scaled deployment should additionally enforce shared ingress limits and provider budget controls.
- Chat history is in browser memory and is discarded on refresh, sign-out or dashboard/identity change. The user must explicitly open another conversation when a signed context expires.

## Extending capabilities

Add a typed intent in `app/schemas/chatbot.py`, register role, required action, scope and suggested question in `app/services/chatbot/access.py`, and implement a read-only handler in `data.py` (or verified guidance in `knowledge.py`). Use existing HRMS services and tenancy/scope filters. Register recognition phrases and an authorized frontend navigation path if available. Extend backend regression fixtures for allowed and denied roles, record and tenant scope, empty data and provider validation. Do not add raw model execution, raw document retrieval, unrestricted search or a mutation capability.
