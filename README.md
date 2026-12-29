# Technomold HRMS SaaS Platform

Multi-tenant HRMS application with a React + Vite frontend (`frontend/`), a FastAPI + SQLAlchemy backend (`backend/`), a Flutter mobile app for Employee and Admin (`mobile_app/`, see `mobile_app/README.md`), and an optional Face Login service (`server/`). The web dashboards and the mobile app share the same backend and database.

> **Version 11.** What changed, the upgrade steps and the known limits are in [`docs/V11-CHANGES.md`](docs/V11-CHANGES.md).

The seven authenticated web dashboards include the shared, read-only HRMS assistant. See [Chatbot architecture, configuration and verification](docs/CHATBOT.md) for supported capabilities and external AI approval settings.

## Prerequisites

- **Node.js** 18+ and **npm**
- **Python** 3.10+ (available on `PATH` as `python` or `py -3`)
- *(Optional)* **PostgreSQL** 15+ if you do not want to use the built-in local SQLite database

## Quick Start (Windows)

### 1. Start the FastAPI Backend (`port 5006`)

Run the helper script from the repository root:

```bat
start_backend.bat
```

What `start_backend.bat` does automatically:
- Copies `backend\.env.example` to `backend\.env` if `backend\.env` does not exist.
- Creates `backend\.venv` and installs `backend\requirements.txt` if not already installed.
- Initializes tables and seeds initial demo accounts on first run (without overwriting existing data).
- Starts Uvicorn at `http://127.0.0.1:5006`.

> **Database Configuration:** By default, `backend\.env.example` leaves `DATABASE_URL=` empty so every developer gets a working local SQLite database (`backend\data\hrms_dashboards.sqlite`) immediately. To use your own local PostgreSQL instance, set `DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/hrms` in `backend\.env`.

### 2. Install & Start the Frontend (`port 5174`)

In a second terminal:

```bat
cd frontend
npm install
npm run dev
```

Open **http://localhost:5174** in your browser.

> `npm run dev` in `frontend/` also auto-starts the FastAPI backend (`5006`) and Face Login server (`5005`) if they are not already listening and their dependencies are installed.

## Connecting to your existing database (hrms_db)

Set `DATABASE_URL` in `backend/.env` to your hrms_db. On start the backend checks that every table it needs exists.
It never drops or rewrites tables, never writes demo data to PostgreSQL (unless `SEED_DEMO_DATA=true`), and if the
login has no DDL rights it simply skips the optional index additions. See `docs/GO-LIVE-CHECKLIST.md`.

## Seeded Development Accounts (local SQLite only)

| Role | Email | Password |
|---|---|---|
| Organization Admin (Head Admin) | `admin@company.in` | `Admin@123` |
| IT Admin | `itadmin@company.in` | `ITAdmin@123` |
| HR | `hr@company.in` | `HR@123` |
| Manager | `manager@company.in` | `Manager@123` |
| Team Lead | `tl@company.in` | `TL@123` |
| Employee | `employee@company.in` | `Employee@123` |

## Verification Commands

- **Backend health check:** `http://127.0.0.1:5006/api/v1/health`
- **Frontend build & tests:**
  ```bat
  cd frontend
  npm run build
  npm test
  ```
- **Backend tests:**
  ```bat
  cd backend
  cd ..
  backend\.venv\Scripts\python.exe -m pytest -q backend/tests
  ```
