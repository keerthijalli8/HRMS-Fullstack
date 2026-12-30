"""One set of field names and values for data shared by the seven dashboards.

Every dashboard reads and writes the same rows, so values are normalised here when they are saved and again
when they are read. That way records saved by older builds also show correctly everywhere.
"""

from __future__ import annotations

import calendar
import json
from datetime import datetime
from typing import Any


def _key(value: Any) -> str:
    return " ".join(str(value or "").replace("_", " ").replace("-", " ").split()).casefold()


def _lookup(table: dict[str, str], value: Any, default: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return default
    return table.get(_key(raw), raw)


# ---------- Tasks ----------

TASK_STATUSES = {
    "to do": "To do", "todo": "To do", "pending": "To do", "open": "To do", "not started": "To do",
    "in progress": "In progress", "started": "In progress", "blocked": "On hold",
    "in review": "In review", "review": "In review",
    "on hold": "On hold",
    "done": "Done", "completed": "Done", "complete": "Done", "closed": "Done",
    "cancelled": "Cancelled", "canceled": "Cancelled",
}


def task_status(value: Any) -> str:
    return _lookup(TASK_STATUSES, value, "To do")


def checklist_items(items: Any) -> list[dict[str, Any]]:
    """Checklist rows always carry both `text` and `title`, and a boolean `done`."""
    result = []
    for index, item in enumerate(items or []):
        row = dict(item) if isinstance(item, dict) else {"text": str(item)}
        text = str(row.get("text") or row.get("title") or row.get("label") or "").strip()
        row.update({
            "id": row.get("id") or f"chk-{index + 1}",
            "text": text,
            "title": text,
            "done": bool(row.get("done", row.get("completed", False))),
        })
        result.append(row)
    return result


def comment_items(items: Any) -> list[dict[str, Any]]:
    """Comments always carry the writer as both `author` and `user`, and the time as `time` and `timestamp`."""
    result = []
    for index, item in enumerate(items or []):
        row = dict(item) if isinstance(item, dict) else {"text": str(item)}
        author = row.get("author") or row.get("user") or row.get("authorName") or "User"
        if isinstance(author, dict):
            author = author.get("name") or "User"
        when = row.get("timestamp") or row.get("time") or row.get("createdAt") or ""
        text = row.get("text") or row.get("message") or row.get("comment") or ""
        row.update({
            "id": row.get("id") or f"c-{index + 1}",
            "author": author, "user": author, "text": text,
            "time": row.get("time") or when, "timestamp": when,
        })
        result.append(row)
    return result


# ---------- Performance ----------

REVIEW_STATUSES = {
    "reviewed": "Completed", "completed": "Completed", "complete": "Completed", "submitted": "Completed",
    "active": "In Progress", "in progress": "In Progress", "draft": "In Progress",
    "pending": "Pending", "not started": "Pending",
    "self submitted": "Self-Submitted",
}


def review_status(value: Any) -> str:
    return _lookup(REVIEW_STATUSES, value, "In Progress")


def review_score(value: Any) -> float:
    """Scores are kept out of 100. A value of 5 or less is a star rating and is converted."""
    try:
        score = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    if 0 < score <= 5:
        score *= 20
    return round(max(0.0, min(100.0, score)), 1)


def feedback_items(items: Any) -> list[dict[str, Any]]:
    """Feedback always carries its text as content/comment/message and its writer as giver/author."""
    result = []
    for index, item in enumerate(items or []):
        row = dict(item) if isinstance(item, dict) else {"content": str(item)}
        text = str(row.get("content") or row.get("comment") or row.get("message") or row.get("text") or "").strip()
        writer = row.get("giver") or row.get("author") or row.get("from") or "Reviewer"
        if isinstance(writer, dict):
            writer = writer.get("name") or "Reviewer"
        when = row.get("date") or row.get("createdAt") or ""
        row.update({
            "id": row.get("id") or f"fb-{index + 1}",
            "content": text, "comment": text, "message": text,
            "giver": writer, "author": writer,
            "date": when, "createdAt": row.get("createdAt") or when,
        })
        result.append(row)
    return result


# ---------- Payroll ----------

PAYROLL_STATUSES = {
    "draft": "Draft", "processed": "Calculated", "processing": "Processing", "calculated": "Calculated",
    "pending approval": "Pending Approval", "submitted": "Pending Approval", "pending": "Pending Approval",
    "approved": "Approved", "finalized": "Locked", "finalised": "Locked", "locked": "Locked",
    "paid": "Paid", "rejected": "Rejected",
}


def payroll_status(value: Any) -> str:
    return _lookup(PAYROLL_STATUSES, value, "Draft")


def pay_period(value: Any) -> str:
    """Store every pay period as 'November 2026', whichever way the page wrote it."""
    text = " ".join(str(value or "").split())
    for fmt in ("%B %Y", "%b %Y", "%Y-%m-%d", "%Y-%m", "%m/%Y", "%m-%Y"):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return f"{calendar.month_name[parsed.month]} {parsed.year}"
    return text


def pay_period_variants(value: Any) -> list[str]:
    """All spellings of one month that may already be stored (lower case, for matching older rows)."""
    canonical = pay_period(value)
    try:
        parsed = datetime.strptime(canonical, "%B %Y")
    except ValueError:
        return [canonical.lower()]
    return [canonical.lower(), parsed.strftime("%b %Y").lower(), parsed.strftime("%Y-%m"), parsed.strftime("%Y-%m-01")]


# ---------- Tickets, announcements, assets ----------

TICKET_STATUSES = {
    "open": "Open", "new": "Open", "reopened": "Open",
    "in progress": "In Progress", "assigned": "In Progress",
    "pending": "Pending", "on hold": "Pending", "waiting": "Pending",
    "breached sla": "In Progress", "sla breached": "In Progress",
    "resolved": "Resolved", "closed": "Closed",
}
TICKET_PRIORITIES = {
    "low": "Low", "normal": "Medium", "medium": "Medium", "high": "High", "urgent": "Urgent", "critical": "Urgent",
}
ANNOUNCEMENT_PRIORITIES = {
    "low": "Low", "normal": "Normal", "medium": "Normal", "important": "Important", "high": "Important",
    "urgent": "Urgent", "critical": "Urgent",
}
ANNOUNCEMENT_STATUSES = {
    "published": "Published", "draft": "Draft", "scheduled": "Scheduled", "archived": "Archived", "expired": "Expired",
}
ASSET_STATUSES = {
    "available": "in stock", "in stock": "in stock", "unassigned": "in stock", "assigned": "assigned",
    "in use": "assigned", "in repair": "in repair", "maintenance": "in repair", "under maintenance": "in repair",
    "retired": "retired", "lost": "lost",
}


def ticket_status(value: Any) -> str:
    return _lookup(TICKET_STATUSES, value, "Open")


def ticket_priority(value: Any) -> str:
    return _lookup(TICKET_PRIORITIES, value, "Medium")


def announcement_priority(value: Any) -> str:
    return _lookup(ANNOUNCEMENT_PRIORITIES, value, "Normal")


def announcement_status(value: Any) -> str:
    return _lookup(ANNOUNCEMENT_STATUSES, value, "Published")


def asset_status(value: Any) -> str:
    return _lookup(ASSET_STATUSES, value, "in stock")


# ---------- Leave ----------

LEAVE_DEFAULT_QUOTAS: dict[str, float | None] = {
    "casual": 12.0, "sick": 10.0, "earned": 15.0, "compoff": 2.0,
    "maternity": 182.0, "paternity": 15.0, "unpaid": None,
}


def leave_bucket(leave_type: Any) -> str:
    low = _key(leave_type)
    words = set(low.replace("(", " ").replace(")", " ").split())
    if "maternity" in low or "ml" in words:
        return "maternity"
    if "paternity" in low or "ptl" in words:
        return "paternity"
    if "comp" in words or "compensatory" in low or "compoff" in low or "co" in words:
        return "compoff"
    if "unpaid" in low or "loss of pay" in low or words & {"lop", "lwp"}:
        return "unpaid"
    if "sick" in low or "medical" in low or "sl" in words:
        return "sick"
    if any(name in low for name in ("earned", "privilege", "annual", "paid leave")) or words & {"el", "pl"}:
        return "earned"
    return "casual"


LEAVE_TYPE_NAMES = {
    "casual": "Casual Leave", "sick": "Sick Leave", "earned": "Earned Leave", "compoff": "Comp-off",
    "maternity": "Maternity Leave", "paternity": "Paternity Leave", "unpaid": "Unpaid Leave (LOP)",
}


def leave_type_name(value: Any) -> str:
    """Privilege and Annual are the same allowance as Earned, and Medical is Sick. Unknown types keep their name."""
    raw = str(value or "").strip()
    bucket = leave_bucket(raw)
    return raw if bucket == "casual" and "casual" not in _key(raw) and _key(raw) != "cl" else LEAVE_TYPE_NAMES[bucket]


# ---------- Employee profile ----------

# Names, ids and bank keys the pages have used for the same thing.
_BANK_KEYS = {
    "holderName": ("holderName", "accountHolder", "accountHolderName"),
    "bankName": ("bankName", "name"),
    "accountNumber": ("accountNumber", "accountNo", "account"),
    "ifsc": ("ifsc", "ifscCode", "IFSC"),
    "branch": ("branch", "branchName"),
}


def _text(value: Any) -> str:
    return str(value or "").strip()


def address_text(value: Any) -> str:
    if isinstance(value, dict):
        parts = [value.get(k) for k in ("flat", "street", "line1", "line2", "city", "state", "pincode")]
        return ", ".join(_text(p) for p in parts if _text(p))
    return _text(value)


def profile_view(profile: dict[str, Any] | None) -> dict[str, Any]:
    """Return a profile that every dashboard can read, without changing what is stored."""
    data = dict(profile or {})

    manager = data.get("reportingManager")
    manager_name = manager_id = manager_title = ""
    if isinstance(manager, dict):
        manager_name = _text(manager.get("name"))
        manager_id = _text(manager.get("id") or manager.get("employeeId"))
        manager_title = _text(manager.get("designation") or manager.get("role"))
    else:
        manager_name = _text(manager)
    manager_name = manager_name or _text(data.get("managerName") or data.get("mgr") or data.get("manager"))
    manager_id = _text(data.get("reportingManagerId") or data.get("managerId")) or manager_id
    data["reportingManager"] = data["managerName"] = data["mgr"] = manager_name
    data["reportingManagerId"] = data["managerId"] = manager_id
    if manager_title:
        data["reportingManagerDesignation"] = manager_title

    contacts = data.get("emergencyContacts")
    contacts = [c for c in contacts if isinstance(c, dict)] if isinstance(contacts, list) else []
    single = data.get("emergencyContact")
    if isinstance(single, str) and single.strip():
        single = {"mobile": single.strip()}
    if not contacts and isinstance(single, dict) and any(_text(v) for v in single.values()):
        contacts = [single]
    data["emergencyContacts"] = [
        {
            **c,
            "name": _text(c.get("name")),
            "relation": _text(c.get("relation") or c.get("relationship")),
            "relationship": _text(c.get("relationship") or c.get("relation")),
            "phone": _text(c.get("phone") or c.get("mobile")),
            "mobile": _text(c.get("mobile") or c.get("phone")),
            "address": address_text(c.get("address")),
        }
        for c in contacts
    ]
    if data["emergencyContacts"]:
        data["emergencyContact"] = data["emergencyContacts"][0]

    bank = data.get("bank") if isinstance(data.get("bank"), dict) else {}
    details = data.get("bankDetails") if isinstance(data.get("bankDetails"), dict) else {}
    merged_bank = {**details, **bank}
    for target, names in _BANK_KEYS.items():
        merged_bank[target] = next((_text(src.get(n)) for src in (bank, details) for n in names if _text(src.get(n))), "")
    merged_bank["accountNumber"] = merged_bank["accountNumber"] or _text(data.get("accountNumber") or data.get("bankAccount"))
    merged_bank["bankName"] = merged_bank["bankName"] or _text(data.get("bankName"))
    merged_bank["ifsc"] = merged_bank["ifsc"] or _text(data.get("ifscCode") or data.get("ifsc"))
    if any(_text(v) for v in merged_bank.values()):
        merged_bank["ifscCode"] = merged_bank["ifsc"]
        data["bank"] = data["bankDetails"] = merged_bank
        data["bankAccount"] = merged_bank["accountNumber"]
        data["bankName"] = merged_bank["bankName"]

    photo = next((data[k] for k in ("avatarUrl", "photoUrl", "photo", "profilePhoto") if _text(data.get(k))), None)
    data["avatarUrl"] = data["photoUrl"] = photo

    dob = _text(data.get("dateOfBirth") or data.get("dob"))
    if dob:
        data["dob"] = data["dateOfBirth"] = dob
    for a, b in (("pan", "panNumber"), ("uan", "uanNumber")):
        value = _text(data.get(a) or data.get(b))
        if value:
            data[a] = data[b] = value
    return data


# Values that only exist to make the view readable. They are dropped when a page sends the whole profile back.
def profile_changes(current: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """Merge profile changes so the newest value wins under every name the field has."""
    merged = {**current, **changes}

    if any(k in changes for k in ("reportingManager", "managerName", "mgr", "manager")):
        source = next(changes[k] for k in ("reportingManager", "managerName", "mgr", "manager") if k in changes)
        name = _text(source.get("name")) if isinstance(source, dict) else _text(source)
        previous = profile_view(current)
        for k in ("reportingManager", "managerName", "mgr"):
            merged[k] = name
        merged.pop("manager", None)
        new_id = _text(changes.get("reportingManagerId") or changes.get("managerId"))
        if not new_id and isinstance(source, dict):
            new_id = _text(source.get("id") or source.get("employeeId"))
        if not new_id and name == previous["reportingManager"]:
            new_id = previous["reportingManagerId"]
        merged["reportingManagerId"] = merged["managerId"] = new_id
    elif "reportingManagerId" in changes or "managerId" in changes:
        merged["reportingManagerId"] = merged["managerId"] = _text(
            changes.get("reportingManagerId") or changes.get("managerId")
        )

    if isinstance(changes.get("emergencyContacts"), list):
        merged.pop("emergencyContact", None)
    elif "emergencyContact" in changes:
        merged.pop("emergencyContacts", None)

    if isinstance(changes.get("bank"), dict) or isinstance(changes.get("bankDetails"), dict):
        newest = changes.get("bank") if isinstance(changes.get("bank"), dict) else changes["bankDetails"]
        before = current.get("bank") if isinstance(current.get("bank"), dict) else {}
        clean = {k: v for k, v in newest.items() if k != "ifscCode" or "ifsc" not in newest}
        merged["bank"] = {**before, **clean}
        for k in ("bankDetails", "bankAccount", "bankName", "ifscCode", "accountNumber"):
            merged.pop(k, None)

    photo_key = next((k for k in ("avatarUrl", "photoUrl", "photo", "profilePhoto") if k in changes), None)
    if photo_key:
        merged["avatarUrl"] = changes[photo_key]
        for k in ("photoUrl", "photo", "profilePhoto"):
            merged.pop(k, None)

    for group in (("dob", "dateOfBirth"), ("pan", "panNumber"), ("uan", "uanNumber")):
        sent = next((k for k in group if k in changes), None)
        if sent:
            for k in group:
                merged[k] = changes[sent]
    return merged


def load_json(raw: str | None, default: Any) -> Any:
    try:
        value = json.loads(raw or "")
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default
