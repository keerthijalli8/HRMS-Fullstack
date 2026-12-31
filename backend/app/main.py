"""FastAPI application entrypoint for HRMS Dashboards & PostgreSQL APIs."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.database import check_tenant_context_secret, get_db, init_db, missing_tables, remove_shared_tokens
from app.core.live_sync import infer_topics_from_path, live_sync_broker
from app.core.security import AppError
from app.db.seed import bootstrap_admin, bootstrap_super_admin, seed_database
from app.routers.compat_hrms import router as compat_hrms_router
from app.routers.compat_state import router as compat_state_router
from app.routers.password_reset import router as password_reset_router
from app.routers.restrictions import router as restrictions_router
from app.routers.v1 import router as v1_router


logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        if get_db not in application.dependency_overrides and "PYTEST_CURRENT_TEST" not in os.environ:
            try:
                logger.info("Connecting to database: %s", settings.database_target)
                try:
                    init_db()
                except Exception as ddl_exc:  # noqa: BLE001
                    # A restricted production login cannot create tables. That is fine as long as
                    # the DB team has already created every table the application uses.
                    missing = missing_tables()
                    if missing:
                        raise RuntimeError(
                            f"Database is missing {len(missing)} table(s): {', '.join(missing[:12])}"
                        ) from ddl_exc
                    logger.warning("Schema changes skipped (no DDL rights); all tables present: %s", ddl_exc)
                check_tenant_context_secret()
                if settings.seed_demo_data:
                    seed_database()
                for step in (remove_shared_tokens, bootstrap_super_admin, bootstrap_admin):
                    try:
                        step()
                    except Exception as boot_exc:  # noqa: BLE001
                        logger.error("%s failed (row-level security or rights?): %s", step.__name__, boot_exc)
            except Exception as exc:  # noqa: BLE001
                if settings.is_production:
                    # Never serve traffic against a database that failed to initialise.
                    logger.error("Startup failed: %s", exc)
                    raise
                logger.warning("Startup init_db/seed_database skipped or failed: %s", exc)
        yield

    application = FastAPI(
        title="Technomold HRMS Dashboards API",
        version="1.0.0",
        description="FastAPI + PostgreSQL backend powering all HRMS dashboards.",
        lifespan=lifespan,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
        openapi_url=None if settings.is_production else "/openapi.json",
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Accept",
            "X-Requested-With",
            "X-Razorpay-Signature",
            "X-Tenant-Id",
        ],
    )

    @application.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if settings.is_production:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response

    @application.middleware("http")
    async def live_sync_mutation_middleware(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path or ""
        if (
            request.method in {"POST", "PUT", "PATCH", "DELETE"}
            and response.status_code < 400
            and not path.startswith("/api/v1/auth/login")
            and not path.startswith("/api/v1/auth/verify")
            and not path.startswith("/api/v1/sync")
            and not getattr(request.state, "skip_live_sync", False)
        ):
            live_sync_broker.bump(
                infer_topics_from_path(path),
                tenant_id=getattr(request.state, "tenant_id", None),
            )
        return response

    @application.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError):
        payload = {
            "success": False,
            "code": exc.code,
            "message": exc.message,
            "error": exc.message,
            **exc.extra,
        }
        return JSONResponse(status_code=exc.status_code, content=payload)

    @application.exception_handler(HTTPException)
    async def http_error_handler(_request: Request, exc: HTTPException):
        msg = str(exc.detail)
        return JSONResponse(
            status_code=exc.status_code,
            content={"success": False, "code": f"HTTP_{exc.status_code}", "message": msg, "error": msg},
        )

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(_request: Request, exc: RequestValidationError):
        errors = exc.errors()
        safe_errors = jsonable_encoder(errors, custom_encoder={ValueError: str, Exception: str})
        first_msg = safe_errors[0].get("msg", "Invalid request payload.") if safe_errors else "Invalid request payload."
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "code": "VALIDATION_ERROR",
                "message": first_msg,
                "error": first_msg,
                "details": safe_errors,
            },
        )

    @application.exception_handler(Exception)
    async def unhandled_error_handler(_request: Request, exc: Exception):
        logger.exception("Unhandled error: %s", exc)
        text_exc = str(exc)
        if "row-level security" in text_exc:
            # The database refused the change for this account. Say so instead of a generic error.
            table = text_exc.split('for table "')[1].split('"')[0] if 'for table "' in text_exc else "this record"
            msg = (f"The database's access rules did not allow this change ({table}). "
                   "Ask your database admin to check the row-level security policy for it.")
            return JSONResponse(status_code=403, content={"success": False, "code": "RLS_DENIED", "message": msg, "error": msg})
        if "OperationalError" in type(exc).__name__ or "connection failed" in text_exc:
            msg = "The database is not reachable right now. Please try again in a moment."
            return JSONResponse(status_code=503, content={"success": False, "code": "DATABASE_UNAVAILABLE", "message": msg, "error": msg})
        msg = "Something went wrong. Please try again."
        return JSONResponse(status_code=500, content={"success": False, "code": "SERVER_ERROR", "message": msg, "error": msg})

    application.include_router(v1_router)
    application.include_router(password_reset_router)
    application.include_router(restrictions_router)
    application.include_router(compat_hrms_router)
    application.include_router(compat_state_router)

    @application.get("/", tags=["Root"])
    def root():
        return {
            "service": "hrms-fastapi-backend",
            "docs": None if settings.is_production else "/docs",
            "health": "/api/v1/health",
            "database": "postgres" if settings.is_postgres else "sqlite",
        }

    return application


app = create_app()
