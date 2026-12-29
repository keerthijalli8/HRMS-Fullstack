"""Typed public request/response and the only permitted model tool arguments."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated

Dashboard = Literal["super-admin", "admin", "hr", "it-admin", "manager", "team-lead", "employee"]
Intent = Literal[
    "platform_overview", "subscriptions", "expiries", "licenses", "billing",
    "employees", "departments", "attendance", "leave_requests", "leave_balance", "leave_policy",
    "payroll", "payslips", "tasks", "approvals", "performance", "shifts", "holidays", "profile",
    "recruitment", "onboarding", "offboarding", "reports", "organization", "permissions", "workflows",
    "assets", "software", "accounts", "tickets", "integrations", "add_employee_help", "leave_help", "payslip_help",
    "unsupported",
]
Period = Literal["today", "yesterday", "this_month", "last_month", "all"]
Scope = Literal["auto", "self", "department", "team"]


class ToolChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent: Intent
    period: Period = "all"
    scope: Scope = "auto"


class ContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dashboard: Dashboard


class ChatRequest(ContextRequest):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
    context_token: Annotated[str, StringConstraints(max_length=2048)] | None = None


class Statistic(BaseModel):
    label: str
    value: int | float | str


class Source(BaseModel):
    label: str
    description: str


class NavigationLink(BaseModel):
    label: str
    path: str


class ChatTable(BaseModel):
    columns: list[str]
    rows: list[list[str | int | float | None]]


class ChatResponse(BaseModel):
    answer: str
    statistics: list[Statistic] = Field(default_factory=list)
    table: ChatTable | None = None
    sources: list[Source] = Field(default_factory=list)
    links: list[NavigationLink] = Field(default_factory=list)
    suggested_questions: list[str] = Field(default_factory=list)
    context_token: str | None = None
    provider: Literal["local", "gemini"] = "local"
    notice: str | None = None


class ChatContext(BaseModel):
    enabled: bool
    dashboard: Dashboard
    welcome: str = ""
    suggested_questions: list[str] = Field(default_factory=list)
    external_provider_enabled: bool = False
