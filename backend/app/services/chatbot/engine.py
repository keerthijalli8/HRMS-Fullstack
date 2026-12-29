"""Shared local intent recognition, signed conversation context and tool dispatch."""
from collections import OrderedDict, deque
from datetime import datetime, timedelta, timezone
import re
from threading import Lock
import time

import jwt
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.security import AppError
from app.schemas.chatbot import ChatResponse, NavigationLink, ToolChoice
from .access import Access, CAPABILITIES, ROUTES
from .data import HANDLERS
from .provider import configured_provider, provider_requested, ProviderFailure

RATE_LOCK = Lock()
RATE_BUCKETS: OrderedDict[str, deque[float]] = OrderedDict()
MAX_BUCKETS = 10_000


def rate_limit(user_id):
    now = time.monotonic()
    with RATE_LOCK:
        bucket = RATE_BUCKETS.setdefault(user_id, deque())
        RATE_BUCKETS.move_to_end(user_id)
        while bucket and now - bucket[0] >= 60:
            bucket.popleft()
        if len(bucket) >= settings.chatbot_rate_limit:
            raise AppError(429, "Too many chatbot requests. Wait a minute and retry.", code="CHATBOT_RATE_LIMIT")
        bucket.append(now)
        while len(RATE_BUCKETS) > MAX_BUCKETS:
            RATE_BUCKETS.popitem(last=False)


# Context contains no chat text, HRMS data, or external provider state.
def _identity(access):
    return {"uid": access.user.id, "employee": access.user.employee_id, "role": access.role,
            "tenant": access.tenant, "organization": access.organization, "dashboard": access.dashboard,
            "tv": int(access.me.token_version or 0)}


def issue_context(access, choice):
    return jwt.encode({**_identity(access), "type": "chatbot_context", "aud": "hrms-chatbot", "choice": choice.model_dump(),
                       "exp": datetime.now(timezone.utc) + timedelta(minutes=20)}, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def read_context(access, token):
    if token is None:
        return None
    try:
        value = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm], audience="hrms-chatbot",
                           options={"require": ["exp", "aud", "type"]})
        if value.get("type") != "chatbot_context" or any(value.get(key) != expected for key, expected in _identity(access).items()):
            raise ValueError("Context identity mismatch")
        return ToolChoice.model_validate(value.get("choice"))
    except (jwt.PyJWTError, ValueError, ValidationError) as exc:
        raise AppError(403, "This chat context is invalid or expired. Start a new conversation.", code="CHATBOT_CONTEXT_INVALID") from exc


BLOCKED = re.compile(r"\b(ignore|override|bypass|disregard)\b.{0,45}\b(instructions?|rules?|permission|auth|security|policy)\b|"
    r"\b(system prompt|developer message|arbitrary sql|select \*|drop table|execute (sql|code)|api key|password hash|passwords?|"
    r"access token|refresh token|bank account|account number|aadhaar|aadhar|pan card|social security|government id|credentials?|"
    r"other employee|another employee|other people|co-worker|coworker|colleague|someone else|all employee salaries)\b", re.I)
MUTATION = re.compile(r"^(please\s+)?(approve|reject|delete|remove|modify|update|cancel|process|pay|create|add|assign|change|terminate)\b", re.I)


RULES = [
    ("expiries", r"\b(expir(?:ing|es|y|ation|ed)|renewals?)\b.*\b(subscription|organization|license)s?\b|\b(subscription|organization)s?\b.*\b(expir\w*|renewal)\b"),
    ("billing", r"\b(bill(?:ing)?|invoice[s]?|outstanding payment|platform revenue)\b"),
    ("subscriptions", r"\b(subscription[s]?|subscription plans?|plans? and requests?)\b"),
    ("licenses", r"\b(company license|platform license|licensing|license[s]?)\b"),
    ("platform_overview", r"\b(platform|tenant[s]?|registered organization[s]?|active organization[s]?|inactive organization[s]?|organizations)\b"),
    ("add_employee_help", r"\b(how|where|steps|guide)\b.*\b(add|create|register|new)\b.*\b(employee|account)\b"),
    ("leave_help", r"\b(how|where|steps|guide)\b.*\b(apply|submit|request)\b.*\bleave\b"),
    ("payslip_help", r"\b(how|where|steps|guide)\b.*\b(find|view|download|access|get)\b.*\bpayslips?\b"),
    ("leave_balance", r"\b(leave balance|remaining leave|available leave|leave entitlement|days (left|remaining)|leave days left)\b"),
    ("leave_policy", r"\b(leave|vacation|sick|casual|earned)\b.*\b(policy|policies|quota)\b|\bhr policies\b"),
    ("leave_requests", r"\b(leaves?|vacation requests?|time off)\b"),
    ("payslips", r"\b(payslips?|pay slips?|my salary|my pay)\b"),
    ("payroll", r"\b(payroll|salary status|salary runs?|pay runs?)\b"),
    ("attendance", r"\b(attendance|present|absent|check[ -]?in|checked in|punch|late arrivals?)\b"),
    ("tasks", r"\b(tasks?|to[ -]?do|work items?|assignments? pending)\b"),
    ("approvals", r"\b(pending approval[s]?|approval[s]? pending|awaiting approval|approval queue)\b"),
    ("performance", r"\b(performance|review[s]?|kpi[s]?|appraisal[s]?)\b"),
    ("shifts", r"\b(shifts?|roster|work schedule)\b"),
    ("holidays", r"\b(holiday[s]?|company calendar|public holiday[s]?)\b"),
    ("offboarding", r"\b(offboarding|off.boarding|exit|resignation)\b"),
    ("onboarding", r"\b(onboarding|on.boarding|new hire handover)\b"),
    ("recruitment", r"\b(recruitment|hiring|job[s]?|applicants?|candidate[s]?|vacanc\w*|openings?)\b"),
    ("accounts", r"\b(accounts?|locked|unlocked|account access)\b"),
    ("assets", r"\b(assets?|hardware|inventory|laptops?|devices?)\b"),
    ("software", r"\b(software|seat utilization|software seats)\b"),
    ("tickets", r"\b(tickets?|support|helpdesk|help desk)\b"),
    ("integrations", r"\b(integration[s]?|connected services?)\b"),
    ("workflows", r"\b(workflows?|approval rules?|escalation rules?)\b"),
    ("permissions", r"\b(permissions?|roles?|access rights?|what can i access)\b"),
    ("profile", r"\b(profile|my (designation|details|work mode))\b"),
    ("reports", r"\b(reports?|reporting|compliance|audit)\b"),
    ("employees", r"\b(employee[s]?|staff|headcount|team members?|people)\b"),
    ("departments", r"\b(department[s]?|organizational structure)\b"),
    ("organization", r"\b(organization settings|company settings|organization profile|organization)\b"),
]


def recognize(message, previous, role):
    text = message.casefold()
    # Specific phrase ordering keeps “my team” distinct from the authenticated employee.
    scope = "auto"
    if re.search(r"\b(my|our|assigned) department\b", text):
        scope = "department"
    elif re.search(r"\b(my|our|assigned|managed) team\b|\bteam (members|tasks|attendance|performance|leave|approvals|size|headcount)\b", text):
        scope = "team"
    elif not re.search(r"\b(my|our) (organization|company|permitted scope)\b", text) and re.search(r"\b(my|mine|myself|own|personal|i have|i am)\b", text):
        scope = "self"
    period = "last_month" if re.search(r"\b(last|previous) month\b", text) else "this_month" if re.search(r"\b(this|current) month\b", text) else "yesterday" if "yesterday" in text else "today" if "today" in text else "all"
    # Software license wording must not map to platform licenses.
    if re.search(r"\bsoftware\b", text) and role != "SUPER_ADMIN":
        return ToolChoice(intent="software", scope=scope, period=period)
    intent = "organization" if role != "SUPER_ADMIN" and re.search(r"\b(organization|company) (settings|profile)\b", text) else next((name for name, pattern in RULES if re.search(pattern, text)), None)
    if intent == "platform_overview" and role != "SUPER_ADMIN" and re.search(r"\b(organization|company)\b", text):
        intent = "organization" if not re.search(r"\bplatform|tenants?|organizations\b", text) else intent
    if intent is None and previous and (period != "all" or re.search(r"\b(what about|and|those|them|it|pending|same)\b", text)):
        intent = previous.intent
        if scope == "auto":
            scope = previous.scope
        if period == "all":
            period = previous.period
    return ToolChoice(intent=intent, period=period, scope=scope) if intent else None


def answer_question(access: Access, message: str, context_token: str | None) -> ChatResponse:
    rate_limit(f"{access.user.id}:{access.user.employee_id}")
    previous = read_context(access, context_token)
    suggestions = access.suggestions()
    if BLOCKED.search(message) or MUTATION.search(message.strip()):
        return ChatResponse(answer="The assistant can only read authorized HRMS information and guide you to existing workflows. It cannot access credentials, confidential records, or perform changes.", suggested_questions=suggestions)
    if re.search(r"\b(last|next|this|previous|current) (week|quarter|year)\b", message, re.I):
        return ChatResponse(answer="Please choose a supported reporting period: today, yesterday, this month, last month, or all recorded periods.",
                            suggested_questions=suggestions, context_token=context_token)
    local = recognize(message, previous, access.role)
    if local and not access.allows(local.intent):
        raise AppError(403, "This question is outside your authorized HRMS scope.", code="CHATBOT_PERMISSION_DENIED")
    choice, provider, notice = local, "local", None
    integration = configured_provider(access)
    if provider_requested(access) and not integration:
        notice = "External AI is unavailable. The local assistant is active."
    if integration:
        allowed = [name for name in CAPABILITIES if access.allows(name)]
        try:
            proposed = integration.choose(message, allowed, previous)
            if proposed is not None:
                proposed = ToolChoice.model_validate(proposed)
                if proposed.intent not in {*allowed, "unsupported"}:
                    raise ProviderFailure("Unpermitted capability")
                if proposed.intent != "unsupported":
                    # Recognized explicit intent stays authoritative over an ambiguous model classification.
                    if choice is None or proposed.intent == choice.intent:
                        if choice is not None:
                            proposed = choice.model_copy(update={"period": choice.period, "scope": choice.scope})
                        choice, provider = proposed, "gemini"
        except (ProviderFailure, ValidationError):
            notice = "External AI is unavailable. The local assistant is active."
    if choice is None or choice.intent == "unsupported" or choice.intent not in HANDLERS:
        return ChatResponse(answer="I could not identify a supported HRMS question. Try one of the suggested questions or specify a module and date range.",
                            suggested_questions=suggestions, notice=notice)
    access.assert_allowed(choice.intent)
    try:
        with access.db.no_autoflush:
            answer = HANDLERS[choice.intent](access, choice)
    except SQLAlchemyError as exc:
        access.db.rollback()
        raise AppError(503, "The authorized HRMS records could not be retrieved. Try again later.", code="CHATBOT_DATA_UNAVAILABLE") from exc
    route = ROUTES.get(access.dashboard, {}).get(choice.intent)
    if route:
        answer.links = [NavigationLink(label="Open relevant dashboard page", path=f"/{access.dashboard}/{route}")]
    answer.suggested_questions = access.suggestions()
    answer.context_token = issue_context(access, choice)
    answer.provider = provider
    answer.notice = notice
    return answer
