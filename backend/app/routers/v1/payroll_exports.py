"""Payroll exports: bank advice (after lock), payroll register and accounting journal.

Flow (same order as Zoho Payroll):
  Draft/Calculated -> Pending Approval -> Approved -> Locked -> Paid

* Bank advice (.xlsx / .csv) is released only once the run is Locked (or Paid), so the
  file sent to the bank always matches the approved, frozen figures.
* The payroll register can be downloaded at any stage for review.
* The journal is the accounting entry for the pay run (salary expense and employer
  contributions against salary payable and statutory liabilities). It is a balanced
  file the finance team can import into their accounting system; no external system
  is called from here.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import AppError, CurrentUser, require_verified_tenant_context
from app.routers.v1.payroll import require_payroll_admin
from app.models.core import Employee, Organization, PayrollRun, PayrollRunItem
from app.services.payroll_service import q2, record_payroll_audit
from app.services.field_rules import payroll_status, profile_view

router = APIRouter(tags=["Payroll exports"])

BANK_RELEASE_STATUSES = {"Locked", "Paid"}
RTGS_MIN = Decimal("200000.00")  # RBI: RTGS is for ₹2 lakh and above


def _get_run(db: Session, user: CurrentUser, run_id: str) -> PayrollRun:
    tenant_id = require_verified_tenant_context(db, user)
    run = db.get(PayrollRun, run_id)
    if not run or run.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Payroll run not found.")
    return run


def _items(db: Session, run: PayrollRun) -> list[PayrollRunItem]:
    rows = db.scalars(select(PayrollRunItem).where(PayrollRunItem.payroll_run_id == run.id)).all()
    return sorted(rows, key=lambda it: (it.employee_name or it.employee_id or "").lower())


def _company_name(db: Session, run: PayrollRun) -> str:
    org = db.get(Organization, run.organization_id) if run.organization_id else None
    if not org and run.tenant_id:
        org = db.scalar(select(Organization).where(Organization.tenant_id == run.tenant_id))
    return org.name if org else "Company"


def _bank(emp: Employee | None) -> dict[str, str]:
    try:
        profile = profile_view(json.loads((emp.profile_json if emp else None) or "{}"))
    except (TypeError, ValueError):
        profile = {}
    bank = profile.get("bank") if isinstance(profile.get("bank"), dict) else {}
    return {
        "holder": str(bank.get("accountHolder") or bank.get("holderName") or (emp.name if emp else "") or ""),
        "bank": str(bank.get("bankName") or ""),
        "account": str(bank.get("accountNumber") or "").replace(" ", ""),
        "ifsc": str(bank.get("ifsc") or "").strip().upper(),
    }


def _generated_at() -> str:
    try:
        tz = ZoneInfo(settings.company_timezone)
    except Exception:  # noqa: BLE001
        tz = ZoneInfo("Asia/Kolkata")
    return datetime.now(tz).strftime("%d %b %Y, %I:%M %p")


def _safe_name(text: str) -> str:
    return "".join(ch if ch.isalnum() else "-" for ch in text).strip("-") or "payroll"


def _xlsx(sheets: list[tuple[str, list[str], list[list[Any]], list[str]]], money_cols: dict[str, set[int]]) -> bytes:
    """sheets: (title, header, rows, preamble lines)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    head_fill = PatternFill("solid", fgColor="1F4E79")
    for title, header, rows, preamble in sheets:
        ws = wb.create_sheet(title[:31])
        r = 1
        for i, line in enumerate(preamble):
            ws.cell(row=r, column=1, value=line).font = Font(bold=(i == 0), size=13 if i == 0 else 10)
            r += 1
        if preamble:
            r += 1
        for c, h in enumerate(header, 1):
            cell = ws.cell(row=r, column=c, value=h)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = head_fill
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        ws.freeze_panes = ws.cell(row=r + 1, column=1)
        for row in rows:
            r += 1
            for c, v in enumerate(row, 1):
                cell = ws.cell(row=r, column=c, value=v)
                if c - 1 in money_cols.get(title, set()) and isinstance(v, (int, float)):
                    cell.number_format = "#,##0.00"
                if isinstance(v, str) and v.isdigit() and len(v) > 10:
                    cell.number_format = "@"  # keep long account numbers as text
        for c, h in enumerate(header, 1):
            width = max([len(str(h))] + [len(str(row[c - 1])) for row in rows if c - 1 < len(row)] + [8])
            ws.column_dimensions[get_column_letter(c)].width = min(width + 2, 45)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _csv(header: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def _file(content: bytes, filename: str, kind: str) -> Response:
    media = ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if kind == "xlsx"
             else "text/csv; charset=utf-8")
    return Response(content=content, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"',
                             "Cache-Control": "no-store"})


# ---------------------------------------------------------------- bank advice

BANK_HEADER = ["S.No", "Employee ID", "Employee Name", "Account Holder", "Bank Name", "Account Number", "IFSC",
               "Payment Mode", "Amount (INR)", "Narration"]


def _bank_rows(db: Session, run: PayrollRun) -> tuple[list[list[Any]], list[list[Any]], Decimal]:
    items = [it for it in _items(db, run) if q2(it.net_salary) > 0]
    emps = {e.id: e for e in db.scalars(select(Employee).where(Employee.id.in_([it.employee_id for it in items] or [""])))}
    rows, missing, total = [], [], Decimal("0.00")
    narration = f"Salary {run.pay_period}"
    for it in items:
        b = _bank(emps.get(it.employee_id))
        net = q2(it.net_salary)
        if not b["account"] or not b["ifsc"]:
            missing.append([it.employee_id, it.employee_name or "", float(net),
                            "Account number missing" if not b["account"] else "IFSC missing"])
            continue
        total += net
        rows.append([len(rows) + 1, it.employee_id, it.employee_name or "", b["holder"], b["bank"], b["account"],
                     b["ifsc"], "RTGS" if net >= RTGS_MIN else "NEFT", float(net), narration])
    return rows, missing, total


@router.get("/payroll/runs/{run_id}/bank-advice.{fmt}")
def bank_advice(run_id: str, fmt: str, user: CurrentUser = Depends(require_payroll_admin), db: Session = Depends(get_db)):
    if fmt not in {"xlsx", "csv"}:
        raise AppError(status.HTTP_404_NOT_FOUND, "Unknown file type.")
    run = _get_run(db, user, run_id)
    if payroll_status(run.status) not in BANK_RELEASE_STATUSES:
        raise AppError(
            status.HTTP_409_CONFLICT,
            f"Lock the payroll before exporting the bank file. This run is '{run.status}'.",
            code="PAYROLL_NOT_LOCKED",
        )
    rows, missing, total = _bank_rows(db, run)
    base = f"bank-advice-{_safe_name(run.pay_period)}"
    record_payroll_audit(db, action="PAYROLL_BANK_ADVICE_EXPORTED", actor_id=user.employee_id, actor_name=user.email,
                         actor_role=user.role, target_id=run.id, target_name=run.pay_period,
                         details={"format": fmt, "employees": len(rows), "total": float(total),
                                  "missingBankDetails": len(missing)})
    db.commit()
    if fmt == "csv":
        return _file(_csv(BANK_HEADER, rows), f"{base}.csv", "csv")
    preamble = [
        f"{_company_name(db, run)} - Salary bank advice",
        f"Pay period: {run.pay_period}    Status: {run.status}    Run ID: {run.id}",
        f"Employees: {len(rows)}    Total amount: INR {total:,.2f}    Generated: {_generated_at()} IST",
    ]
    sheets = [("Bank Advice", BANK_HEADER, rows + [["", "", "", "", "", "", "", "Total", float(total), ""]], preamble)]
    if missing:
        sheets.append(("Missing bank details", ["Employee ID", "Employee Name", "Net Pay (INR)", "Issue"], missing,
                       ["These employees are NOT in the bank file. Pay them separately or add their bank details."]))
    return _file(_xlsx(sheets, {"Bank Advice": {8}, "Missing bank details": {2}}), f"{base}.xlsx", "xlsx")


# ---------------------------------------------------------------- register

REGISTER_HEADER = ["Employee ID", "Employee Name", "Department", "Basic", "HRA", "DA", "Special Allowance",
                   "Conveyance", "Medical", "Other Allowances", "Bonus", "Benefits", "Reimbursements",
                   "LOP Days", "LOP Deduction", "Gross", "Employee PF", "Professional Tax", "TDS",
                   "Other Deductions", "Total Deductions", "Net Pay", "Employer PF", "Gratuity", "Insurance",
                   "Employer Contributions", "Cost to Company"]


@router.get("/payroll/runs/{run_id}/register.{fmt}")
def payroll_register(run_id: str, fmt: str, user: CurrentUser = Depends(require_payroll_admin), db: Session = Depends(get_db)):
    if fmt not in {"xlsx", "csv"}:
        raise AppError(status.HTTP_404_NOT_FOUND, "Unknown file type.")
    run = _get_run(db, user, run_id)
    rows: list[list[Any]] = []
    totals = [0.0] * (len(REGISTER_HEADER) - 3)
    for it in _items(db, run):
        vals = [it.basic_salary, it.hra, it.da, it.special_allowance, it.conveyance_allowance, it.medical_allowance,
                it.other_allowances, it.bonus_amount, it.benefit_amount, it.reimbursement_amount, it.lop_days,
                it.lop_deduction, it.gross_salary, it.employee_pf, it.professional_tax, it.tds, it.other_deductions,
                it.total_deductions, it.net_salary, it.employer_pf, it.gratuity, it.insurance,
                it.employer_contributions, q2(it.gross_salary) + q2(it.employer_contributions)]
        nums = [float(q2(v)) for v in vals]
        totals = [a + b for a, b in zip(totals, nums)]
        rows.append([it.employee_id, it.employee_name or "", it.department or ""] + nums)
    base = f"payroll-register-{_safe_name(run.pay_period)}"
    if fmt == "csv":
        return _file(_csv(REGISTER_HEADER, rows), f"{base}.csv", "csv")
    preamble = [f"{_company_name(db, run)} - Payroll register",
                f"Pay period: {run.pay_period}    Status: {run.status}    Employees: {len(rows)}",
                f"Generated: {_generated_at()} IST"]
    rows.append(["", "Total", ""] + [round(t, 2) for t in totals])
    money = set(range(3, len(REGISTER_HEADER))) - {13}
    return _file(_xlsx([("Payroll Register", REGISTER_HEADER, rows, preamble)], {"Payroll Register": money}),
                 f"{base}.xlsx", "xlsx")


# ---------------------------------------------------------------- journal

JOURNAL_HEADER = ["Account", "Account Type", "Debit (INR)", "Credit (INR)", "Description"]


def journal_lines(items: list[PayrollRunItem], period: str) -> list[list[Any]]:
    s = lambda attr: sum((q2(getattr(it, attr)) for it in items), Decimal("0.00"))  # noqa: E731
    gross, net = s("gross_salary"), s("net_salary")
    lop = s("lop_deduction")
    emp_pf, er_pf, pt, tds = s("employee_pf"), s("employer_pf"), s("professional_tax"), s("tds")
    other_ded, gratuity, insurance = s("other_deductions"), s("gratuity"), s("insurance")
    reimb = s("reimbursement_amount")
    er_total = s("employer_contributions")
    other_er = er_total - er_pf - gratuity - insurance
    lines = [
        ["Salaries and Employee Wages", "Expense", gross - reimb - lop, 0, f"Gross salary less LOP {period}"],
        ["Employee Reimbursements", "Expense", reimb, 0, "Reimbursements paid through payroll"],
        ["Employer PF Contribution", "Expense", er_pf, 0, "Employer share of PF"],
        ["Gratuity Expense", "Expense", gratuity, 0, "Gratuity provision for the month"],
        ["Employee Insurance", "Expense", insurance, 0, "Group insurance"],
        ["Other Employer Contributions", "Expense", other_er, 0, "Other employer costs"],
        ["Salaries Payable", "Liability", 0, net, "Net pay due to employees"],
        ["PF Payable", "Liability", 0, emp_pf + er_pf, "Employee + employer PF"],
        ["Professional Tax Payable", "Liability", 0, pt, "PT deducted"],
        ["TDS Payable (Salaries)", "Liability", 0, tds, "Income tax deducted at source"],
        ["Other Deductions Payable", "Liability", 0, other_ded, "Loans, advances and other recoveries"],
        ["Gratuity Payable", "Liability", 0, gratuity, "Provision for gratuity"],
        ["Insurance Payable", "Liability", 0, insurance, "Premium payable"],
        ["Other Employer Contributions Payable", "Liability", 0, other_er, "Other employer costs payable"],
    ]
    out = [[a, t, float(q2(d)), float(q2(c)), desc] for a, t, d, c, desc in lines if q2(d) or q2(c)]
    diff = round(sum(r[2] for r in out) - sum(r[3] for r in out), 2)
    if diff:  # rounding differences from item-level figures go to a visible suspense line
        out.append(["Payroll Rounding Differences", "Expense", 0 if diff > 0 else -diff, diff if diff > 0 else 0,
                    "Rounding"])
    return out


@router.get("/payroll/runs/{run_id}/journal.{fmt}")
def payroll_journal(run_id: str, fmt: str, user: CurrentUser = Depends(require_payroll_admin), db: Session = Depends(get_db)):
    if fmt not in {"xlsx", "csv", "json"}:
        raise AppError(status.HTTP_404_NOT_FOUND, "Unknown file type.")
    run = _get_run(db, user, run_id)
    if run.status not in {"Approved", "Locked", "Paid"}:
        raise AppError(status.HTTP_409_CONFLICT, "The journal is available once the pay run is approved.",
                       code="PAYROLL_NOT_APPROVED")
    lines = journal_lines(_items(db, run), run.pay_period)
    if fmt == "json":
        return {"success": True, "data": {"runId": run.id, "payPeriod": run.pay_period, "status": run.status,
                                          "lines": [dict(zip(["account", "type", "debit", "credit", "description"], l))
                                                    for l in lines],
                                          "totalDebit": round(sum(l[2] for l in lines), 2),
                                          "totalCredit": round(sum(l[3] for l in lines), 2)}}
    base = f"payroll-journal-{_safe_name(run.pay_period)}"
    if fmt == "csv":
        return _file(_csv(JOURNAL_HEADER, lines), f"{base}.csv", "csv")
    preamble = [f"{_company_name(db, run)} - Payroll journal entry",
                f"Pay period: {run.pay_period}    Status: {run.status}    Run ID: {run.id}",
                f"Generated: {_generated_at()} IST"]
    rows = lines + [["Total", "", round(sum(l[2] for l in lines), 2), round(sum(l[3] for l in lines), 2), ""]]
    return _file(_xlsx([("Journal", JOURNAL_HEADER, rows, preamble)], {"Journal": {2, 3}}), f"{base}.xlsx", "xlsx")
