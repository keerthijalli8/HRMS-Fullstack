"""Provider abstraction. Gemini receives only allowlisted query vocabulary, never HRMS records."""
from typing import Protocol
from threading import BoundedSemaphore
import re

import httpx
from pydantic import ValidationError

from app.core.config import settings
from app.schemas.chatbot import ToolChoice


# Drop names, identifiers, arbitrary numbers, emails, punctuation and unknown terms before egress.
# These vocabulary tokens are the only user-derived content an approved provider can receive.
VOCABULARY = frozenset('''how many much what which when where who why show find list count total number status
active inactive registered organization organizations tenant tenants platform usage subscription subscriptions plan plans
requests request expires expiring expired expiry expiration license licenses licensing billing bill invoices invoice
employee employees staff people workforce department departments team teams member members squad assigned
attendance present absent today yesterday tomorrow check checkin checked late half day days currently
leave leaves balance remaining paid unpaid policy policies vacation time off sick casual earned
payroll pay run runs salary payslip payslips finance released current month last this previous
pending approvals approval approved reject rejected outstanding open completed closed cancelled tasks task
performance review reviews goals score shifts shift schedule roster holidays holiday upcoming calendar
profile personal my mine own me details account accounts user users lock locked access permission permissions role roles
recruitment recruit hiring candidate candidates applicants applicant job jobs opening openings onboarding handover offboarding exit
reports report compliance settings organization structure workflow workflows configuration integrations integration connected
asset assets hardware inventory software tickets ticket support helpdesk add create new apply download view help guide
for of in on at from about and or the to is are was were can do does i have had get need by with not
summary overview statistics numbers progress available released record records company'''.split())


def minimized_question(question: str) -> str:
    # Tokenize only alphabetic words. Exclude complete email/URL tokens before tokenization.
    clean = re.sub(r"\S+@\S+|https?://\S+", " ", question.casefold())
    return " ".join(word for word in re.findall(r"[a-z]+", clean) if word in VOCABULARY)[:500]


class Provider(Protocol):
    def choose(self, question: str, allowed: list[str], previous: ToolChoice | None) -> ToolChoice | None: ...


class ProviderFailure(Exception):
    """No provider details, request contents or credentials are included in the response."""


PROVIDER_SLOTS = BoundedSemaphore(8)


class GeminiProvider:
    def choose(self, question: str, allowed: list[str], previous: ToolChoice | None) -> ToolChoice | None:
        if not PROVIDER_SLOTS.acquire(blocking=False):
            raise ProviderFailure("Provider is busy")
        try:
            return self._choose(question, allowed, previous)
        finally:
            PROVIDER_SLOTS.release()

    def _choose(self, question: str, allowed: list[str], previous: ToolChoice | None) -> ToolChoice | None:
        safe_question = minimized_question(question)
        if not safe_question:
            return None
        model = settings.gemini_model
        if not settings.gemini_api_key or not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", model):
            raise ProviderFailure("Provider configuration unavailable")
        # The model has one declarative tool, no SQL, network, data or execution access.
        payload = {
            "systemInstruction": {"parts": [{"text": "Classify the normalized HRMS request using exactly one select_intent function call. "
                "Select unsupported if the request is unclear. Never provide data or invent statistics. "
                "Period refers to recorded dates; choose all if unspecified. Scope auto means the server determines scope."}]},
            "contents": [{"role": "user", "parts": [{"text": f"Request terms: {safe_question}\n"
                f"Previous tool: {previous.intent if previous and previous.intent in allowed else 'none'}"}]}],
            "tools": [{"functionDeclarations": [{"name": "select_intent", "description": "Select the requested read-only HRMS capability.",
                "parameters": {"type": "OBJECT", "properties": {
                    "intent": {"type": "STRING", "enum": [*allowed, "unsupported"]},
                    "period": {"type": "STRING", "enum": ["today", "yesterday", "this_month", "last_month", "all"]},
                    "scope": {"type": "STRING", "enum": ["auto", "self", "department", "team"]}},
                    "required": ["intent", "period", "scope"]}}]}],
            "toolConfig": {"functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": ["select_intent"]}},
            "generationConfig": {"temperature": 0, "maxOutputTokens": 400},
        }
        try:
            with httpx.Client(timeout=httpx.Timeout(settings.chatbot_request_timeout), follow_redirects=False) as client:
                response = client.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    headers={"x-goog-api-key": settings.gemini_api_key}, json=payload)
                response.raise_for_status()
                candidates = response.json()["candidates"]
            if len(candidates) != 1:
                raise ProviderFailure("Invalid function response")
            calls = [part["functionCall"] for part in candidates[0]["content"]["parts"] if "functionCall" in part]
            if len(calls) != 1 or calls[0].get("name") != "select_intent":
                raise ProviderFailure("Invalid function response")
            choice = ToolChoice.model_validate(calls[0].get("args"))
            if choice.intent not in {*allowed, "unsupported"}:
                raise ProviderFailure("Unauthorized function response")
            return choice
        except (httpx.HTTPError, ValidationError, KeyError, ValueError, TypeError, AttributeError, IndexError) as exc:
            raise ProviderFailure("AI provider unavailable or returned invalid arguments") from exc


def provider_requested(access):
    if settings.chatbot_provider != "gemini" or not settings.chatbot_external_ai_approved:
        return False
    if access.role == "SUPER_ADMIN":
        return settings.chatbot_external_ai_platform_approved
    return bool(access.tenant and access.tenant in settings.chatbot_external_ai_tenants)


def configured_provider(access) -> Provider | None:
    if not provider_requested(access) or not settings.gemini_api_key:
        return None
    return GeminiProvider()
