"""Isolated regression tests for POST /api/v1/payments/webhook malformed JSON & invalid UTF-8 handling."""

from __future__ import annotations

import hashlib
import hmac

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import Base, get_db
from app.main import create_app


TEST_WEBHOOK_SECRET = "unit-test-only-webhook-secret"


def _sign(body: bytes, secret: str = TEST_WEBHOOK_SECRET) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


@pytest.fixture()
def webhook_client(monkeypatch):
    schema_map = {t.schema: None for t in Base.metadata.tables.values() if t.schema}
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        execution_options={"schema_translate_map": schema_map},
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    monkeypatch.setattr(settings, "razorpay_webhook_secret", TEST_WEBHOOK_SECRET)

    app = create_app()

    def override_get_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
    app.dependency_overrides.clear()


def test_webhook_missing_secret_returns_503(webhook_client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "razorpay_webhook_secret", "")
    res = webhook_client.post("/api/v1/payments/webhook", content=b"{}")
    assert res.status_code == 503
    assert "not configured" in res.json()["message"].lower()


def test_webhook_invalid_signature_returns_400(webhook_client: TestClient):
    body = b'{"event": "payment.captured"}'
    res = webhook_client.post(
        "/api/v1/payments/webhook",
        headers={"X-Razorpay-Signature": "deadbeef", "Content-Type": "application/json"},
        content=body,
    )
    assert res.status_code == 400
    assert res.json()["message"] == "Invalid webhook signature."


@pytest.mark.parametrize(
    "raw_body",
    [
        b"{",
        b"not-json-at-all",
        b"\xff\xfe\x00\x01",
        b"[]",
        b'"string"',
        b"123",
        b"null",
    ],
)
def test_webhook_signed_malformed_json_or_invalid_utf8_returns_400(webhook_client: TestClient, raw_body: bytes):
    res = webhook_client.post(
        "/api/v1/payments/webhook",
        headers={"X-Razorpay-Signature": _sign(raw_body), "Content-Type": "application/json"},
        content=raw_body,
    )
    assert res.status_code == 400, f"{raw_body!r} -> {res.status_code}: {res.text}"
    assert res.json()["message"] == "Invalid JSON webhook payload."
    assert "Traceback" not in res.text
    assert "UnicodeDecodeError" not in res.text
    assert "JSONDecodeError" not in res.text


def test_webhook_signed_valid_json_without_order_id_returns_200_ignored(webhook_client: TestClient):
    body = b'{"event": "ping", "payload": {}}'
    res = webhook_client.post(
        "/api/v1/payments/webhook",
        headers={"X-Razorpay-Signature": _sign(body), "Content-Type": "application/json"},
        content=body,
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"received": True, "ignored": True}


@pytest.mark.parametrize(
    "raw_body",
    [
        b'{"payload": null}',
        b'{"payload": {"payment": null}}',
        b'{"payload": {"payment": {"entity": null}}}',
        b'{"payload": "string"}',
        b'{"payload": []}',
        b'{"payload": {"payment": "string"}}',
        b'{"payload": {"payment": []}}',
        b'{"payload": {"payment": {"entity": "string"}}}',
        b'{"payload": {"payment": {"entity": []}}}',
    ],
)
def test_webhook_signed_null_or_non_dict_nested_payload_returns_400(
    webhook_client: TestClient, raw_body: bytes
):
    res = webhook_client.post(
        "/api/v1/payments/webhook",
        headers={"X-Razorpay-Signature": _sign(raw_body), "Content-Type": "application/json"},
        content=raw_body,
    )
    assert res.status_code == 400, f"{raw_body!r} -> {res.status_code}: {res.text}"
    assert res.json()["message"] == "Invalid JSON webhook payload."
    assert "AttributeError" not in res.text
    assert "Traceback" not in res.text


def test_webhook_signed_missing_payload_returns_200_ignored(webhook_client: TestClient):
    body = b'{"event": "payment.captured"}'
    res = webhook_client.post(
        "/api/v1/payments/webhook",
        headers={"X-Razorpay-Signature": _sign(body), "Content-Type": "application/json"},
        content=body,
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"received": True, "ignored": True}
