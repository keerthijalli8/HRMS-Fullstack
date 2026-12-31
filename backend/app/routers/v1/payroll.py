"""Complete HR Payroll router: Salary Structures, Server-Side Calculation, Lifecycle, Bonuses, LOP, Benefits, Reimbursements & PDF Payslips."""

from __future__ import annotations

import calendar
import json
import os
import secrets
from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    AppError,
    CurrentUser,
    HR_ROLES,
    authenticate,
    get_leave_accessible_employee_ids,
    get_task_team_employee_ids,
    require_hr,
    require_verified_tenant_context,
)
from app.deps import require_permission
from app.models.core import (
    AttendanceRecord,
    AuditEvent,
    BenefitConfig,
    BonusBatch,
    BonusItem,
    Employee,
    EmployeeBenefitAssignment,
    Holiday,
    LeaveRequest,
    LopRecord,
    Organization,
    PayrollRun,
    PayrollRunItem,
    PayslipRecord,
    Reimbursement,
    ReimbursementAttachment,
    SalaryStructure,
)
from app.services.payroll_pdf import generate_payslip_pdf
from app.services.payroll_service import (
    BONUS_ALLOWED_TRANSITIONS,
    BONUS_APPROVAL_LIMIT,
    PAYROLL_ALLOWED_TRANSITIONS,
    REIMBURSEMENT_ALLOWED_TRANSITIONS,
    ZERO,
    compute_attendance_summary,
    compute_employee_payroll_item,
    compute_salary_structure_from_ctc,
    date_ranges_overlap,
    now_iso,
    q2,
    record_payroll_audit,
    resolve_payroll_cutoff,
)
from app.services.field_rules import pay_period as normalize_pay_period, pay_period_variants, payroll_status

router = APIRouter(tags=["Payroll, Salary Structures, LOP, Benefits, Bonuses & Reimbursements"])

_PAYROLL_ADMIN_ROLES = {"SUPER_ADMIN", "ADMIN", "HR", "HR_ADMIN"}


def require_payroll_admin(user: CurrentUser = Depends(require_hr)) -> CurrentUser:
    """Restrict privileged payroll mutations and sensitive exports to HR/Admin roles (excludes MANAGER)."""
    if (user.role or "").strip().upper() not in _PAYROLL_ADMIN_ROLES:
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "Only HR or Organization Admin can perform this payroll action.",
        )
    return user
# Pay run states in which employees can see and download their payslips.
RELEASED_RUN_STATUSES = ("Approved", "Locked", "Paid")


def _role(user: CurrentUser) -> str:
    return (user.role or "").strip().upper()


def _deny_it_admin_salary(user: CurrentUser) -> None:
    if _role(user) in {"IT_ADMIN", "IT ADMINISTRATION"}:
        raise AppError(status.HTTP_403_FORBIDDEN, "IT Administration does not have access to salary or payroll data.")


def _payroll_employee_ids(db: Session, user: CurrentUser) -> set[str]:
    return set(get_leave_accessible_employee_ids(db, user) or [])


def _require_payroll_employee(db: Session, user: CurrentUser, employee_id: str) -> str:
    employee_id = employee_id.strip()
    if employee_id not in _payroll_employee_ids(db, user):
        raise AppError(status.HTTP_404_NOT_FOUND, "Employee is outside the authorized payroll scope.")
    return employee_id


def _require_tenant_employee(db: Session, tenant_id: str, employee_id: str) -> Employee:
    emp = db.get(Employee, employee_id.strip())
    if not emp:
        raise AppError(status.HTTP_404_NOT_FOUND, "Employee not found.")
    if emp.organization_id:
        org = db.get(Organization, emp.organization_id)
        if not org or org.tenant_id != tenant_id:
            raise AppError(status.HTTP_403_FORBIDDEN, "Employee does not belong to your tenant.")
    return emp


def _d(v: Any) -> float:
    return float(q2(v))


def _serialize_run(r: PayrollRun, items: list[PayrollRunItem] | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": r.id,
        "tenantId": r.tenant_id,
        "payPeriod": normalize_pay_period(r.pay_period),
        "pay_period": normalize_pay_period(r.pay_period),
        "status": payroll_status(r.status),
        "employeeCount": r.employee_count,
        "employee_count": r.employee_count,
        "totalGross": _d(r.total_gross),
        "total_gross": _d(r.total_gross),
        "totalDeductions": _d(r.total_deductions),
        "total_deductions": _d(r.total_deductions),
        "totalNet": _d(r.total_net),
        "total_net": _d(r.total_net),
        "totalEmployerContributions": _d(getattr(r, "total_employer_contributions", 0)),
        "policy": json.loads(getattr(r, "policy_json", None) or "{}"),
        "createdBy": getattr(r, "created_by", None),
        "submittedBy": getattr(r, "submitted_by", None),
        "submittedAt": getattr(r, "submitted_at", None),
        "approvedBy": getattr(r, "approved_by", None),
        "approvedAt": getattr(r, "approved_at", None),
        "approvalComment": getattr(r, "approval_comment", None),
        "rejectedBy": getattr(r, "rejected_by", None),
        "rejectedAt": getattr(r, "rejected_at", None),
        "rejectionReason": getattr(r, "rejection_reason", None),
        "lockedBy": getattr(r, "locked_by", None),
        "lockedAt": getattr(r, "locked_at", None),
        "unlockedBy": getattr(r, "unlocked_by", None),
        "unlockedAt": getattr(r, "unlocked_at", None),
        "unlockReason": getattr(r, "unlock_reason", None),
        "paidBy": getattr(r, "paid_by", None),
        "paidAt": getattr(r, "paid_at", None),
        "createdAt": r.created_at,
        "created_at": r.created_at,
        "updatedAt": getattr(r, "updated_at", None),
    }
    if items is not None:
        data["items"] = [_serialize_run_item(it) for it in items]
        data["totalLopDeduction"] = round(sum(_d(it.lop_deduction) for it in items), 2)
        first_att = (json.loads(items[0].breakdown_json or "{}").get("attendance") if items else None) or {}
        if first_att.get("cutoffStart") or first_att.get("cutoffEnd"):
            data["cutoffStart"] = first_att.get("cutoffStart")
            data["cutoffEnd"] = first_att.get("cutoffEnd")
            data["cutoffLabel"] = first_att.get("cutoffLabel") or f"{first_att.get('cutoffStart')} – {first_att.get('cutoffEnd')}"
            data["periodDays"] = first_att.get("periodDays")
        missing_att_emps = []
        for it in items:
            try:
                it_warns = json.loads(it.warnings_json or "[]")
            except Exception:
                it_warns = []
            if "NO_ATTENDANCE_RECORDS" in it_warns:
                missing_att_emps.append({"employeeId": it.employee_id, "employeeName": it.employee_name or it.employee_id})
        data["missingAttendanceCount"] = len(missing_att_emps)
        data["missingAttendanceEmployees"] = missing_att_emps
        run_policy = data.get("policy") if isinstance(data.get("policy"), dict) else {}
        require_att = run_policy.get("requireAttendanceForConfirmation", True)
        no_calculated_items = len(items) == 0
        is_provisional = (
            (bool(missing_att_emps) or no_calculated_items)
            and bool(require_att)
            and r.status not in {"Approved", "Locked", "Paid"}
        )
        data["validationStatus"] = "Attendance Validation Pending" if is_provisional else "Validated"
        data["totalsAreProvisional"] = is_provisional
        data["canConfirm"] = (r.status in {"Draft", "Calculated"}) and (not is_provisional)
        data["provisionalGross"] = _d(r.total_gross) if is_provisional else None
        data["provisionalLopDeduction"] = data["totalLopDeduction"] if is_provisional else None
        data["provisionalDeductions"] = _d(r.total_deductions) if is_provisional else None
        data["provisionalNet"] = _d(r.total_net) if is_provisional else None
        data["validatedGross"] = None if is_provisional else _d(r.total_gross)
        data["validatedLopDeduction"] = None if is_provisional else data["totalLopDeduction"]
        data["validatedDeductions"] = None if is_provisional else _d(r.total_deductions)
        data["validatedNet"] = None if is_provisional else _d(r.total_net)
    return data


def _serialize_run_item(it: PayrollRunItem) -> dict[str, Any]:
    return {
        "id": it.id,
        "payrollRunId": it.payroll_run_id,
        "employeeId": it.employee_id,
        "employeeName": it.employee_name or it.employee_id,
        "department": it.department or "",
        "salaryStructureId": it.salary_structure_id,
        "basicSalary": _d(it.basic_salary),
        "hra": _d(it.hra),
        "da": _d(it.da),
        "specialAllowance": _d(it.special_allowance),
        "conveyanceAllowance": _d(it.conveyance_allowance),
        "medicalAllowance": _d(it.medical_allowance),
        "otherAllowances": _d(it.other_allowances),
        "grossSalary": _d(it.gross_salary),
        "lopDays": _d(it.lop_days),
        "lopDeduction": _d(it.lop_deduction),
        "bonusAmount": _d(it.bonus_amount),
        "benefitAmount": _d(it.benefit_amount),
        "reimbursementAmount": _d(it.reimbursement_amount),
        "employeePf": _d(it.employee_pf),
        "employerPf": _d(it.employer_pf),
        "gratuity": _d(it.gratuity),
        "insurance": _d(it.insurance),
        "professionalTax": _d(it.professional_tax),
        "tds": _d(it.tds),
        "otherDeductions": _d(it.other_deductions),
        "totalDeductions": _d(it.total_deductions),
        "employerContributions": _d(it.employer_contributions),
        "netSalary": _d(it.net_salary),
        "breakdown": (bd := json.loads(it.breakdown_json or "{}")),
        "attendance": bd.get("attendance") or {},
        "warnings": json.loads(it.warnings_json or "[]"),
        "status": it.status,
    }


def _serialize_payslip(p: PayslipRecord) -> dict[str, Any]:
    return {
        "id": p.id,
        "payrollRunId": p.payroll_run_id,
        "salaryStructureId": getattr(p, "salary_structure_id", None),
        "employeeId": p.employee_id,
        "employeeName": p.employee_name or p.employee_id,
        "payPeriod": normalize_pay_period(p.pay_period),
        "grossSalary": _d(p.gross_salary),
        "totalDeductions": _d(p.total_deductions),
        "netSalary": _d(p.net_salary),
        "status": p.status,
        "breakdown": json.loads(p.breakdown_json or "{}"),
        "pdfUrl": f"/api/v1/payroll/payslips/{p.id}/pdf",
        "createdAt": p.created_at,
    }


def _parse_money_value(raw: Any) -> Decimal:
    """Safely parse numbers, numeric strings, or '6.5 L' strings into a non-negative Decimal."""
    if raw is None or isinstance(raw, bool):
        return ZERO
    if isinstance(raw, Decimal):
        return max(ZERO, raw)
    if isinstance(raw, (int, float)):
        try:
            d = Decimal(str(raw))
            return max(ZERO, d) if d.is_finite() else ZERO
        except Exception:
            return ZERO
    text = str(raw).strip()
    if not text:
        return ZERO
    import re
    lakh_match = re.search(r"([\d,.]+)\s*(?:lpa|lakhs?|l)\b", text, re.IGNORECASE)
    if lakh_match:
        try:
            val = Decimal(lakh_match.group(1).replace(",", ""))
            return max(ZERO, val * Decimal("100000"))
        except Exception:
            return ZERO
    cleaned = re.sub(r"[^\d.\-]", "", text)
    if not cleaned or cleaned in {"-", ".", "-."}:
        return ZERO
    try:
        d = Decimal(cleaned)
        return max(ZERO, d) if d.is_finite() else ZERO
    except Exception:
        return ZERO


def _resolve_employee_monthly_gross(emp: Employee | None, sal: SalaryStructure | None) -> Decimal:
    """Resolve an employee's monthly gross salary from SalaryStructure or profile JSON."""
    if sal is not None:
        gross = q2(sal.gross_salary)
        if gross > ZERO:
            return gross
        monthly_ctc = q2(sal.monthly_ctc)
        if monthly_ctc > ZERO:
            return monthly_ctc
        annual_ctc = q2(sal.annual_ctc)
        if annual_ctc > ZERO:
            return q2(annual_ctc / Decimal("12"))
        basic = q2(sal.basic_salary)
        if basic > ZERO:
            return basic

    if emp is not None and getattr(emp, "profile_json", None):
        try:
            profile = json.loads(emp.profile_json or "{}")
        except Exception:
            profile = {}
        if isinstance(profile, dict):
            for key in ("grossSalary", "grossMonthly", "gross", "monthlyCTC", "monthlyCtc"):
                val = _parse_money_value(profile.get(key))
                if val > ZERO:
                    return q2(val)
            for key in ("annualCTC", "annualCtc", "ctc"):
                val = _parse_money_value(profile.get(key))
                if val > ZERO:
                    return q2(val / Decimal("12"))
            for obj_key in ("salary", "salary_breakdown"):
                obj = profile.get(obj_key)
                if isinstance(obj, dict):
                    for key in ("gross", "grossSalary", "monthlyCTC", "monthlyCtc"):
                        val = _parse_money_value(obj.get(key))
                        if val > ZERO:
                            return q2(val)
                    for key in ("annualCTC", "annualCtc", "ctc"):
                        val = _parse_money_value(obj.get(key))
                        if val > ZERO:
                            return q2(val / Decimal("12"))
                    basic_val = _parse_money_value(obj.get("basic") or obj.get("basicSalary"))
                    if basic_val > ZERO:
                        return q2(basic_val)
                elif isinstance(obj, (str, int, float)):
                    raw_str = str(obj).strip()
                    val = _parse_money_value(raw_str)
                    if val > ZERO:
                        if "l" in raw_str.lower() or val > Decimal("300000"):
                            return q2(val / Decimal("12"))
                        return q2(val)
            for key in ("basicSalary", "basic"):
                val = _parse_money_value(profile.get(key))
                if val > ZERO:
                    return q2(val)
    return ZERO


def _serialize_lop(
    l: LopRecord,
    *,
    emp: Employee | None = None,
    sal: SalaryStructure | None = None,
) -> dict[str, Any]:
    days_val = float(l.days or 0)
    days_dec = q2(days_val)
    daily_rate = q2(getattr(l, "daily_rate", 0))
    deduction = q2(l.deduction_amount)

    if (daily_rate <= ZERO or deduction <= ZERO) and days_dec > ZERO:
        monthly_gross = _resolve_employee_monthly_gross(emp, sal)
        if monthly_gross > ZERO:
            if daily_rate <= ZERO:
                daily_rate = q2(monthly_gross / Decimal("30"))
            if deduction <= ZERO:
                deduction = q2(daily_rate * days_dec)
        elif daily_rate > ZERO and deduction <= ZERO:
            deduction = q2(daily_rate * days_dec)
        elif deduction > ZERO and daily_rate <= ZERO:
            daily_rate = q2(deduction / days_dec)

    return {
        "id": l.id,
        "employeeId": l.employee_id,
        "employeeName": l.employee_name or (emp.name if emp else l.employee_id),
        "department": l.department or (emp.department if emp else "General"),
        "designation": (emp.designation if emp and emp.designation else "Team Member"),
        "payrollMonth": l.payroll_month,
        "fromDate": l.from_date,
        "toDate": l.to_date,
        "days": days_val,
        "lopDays": days_val,
        "lopType": l.lop_type,
        "reason": l.reason or "",
        "remarks": getattr(l, "reviewed_comment", None) or "",
        "dailyRate": _d(daily_rate),
        "deductionAmount": _d(deduction),
        "totalDeduction": _d(deduction),
        "status": l.status,
        "reviewedBy": l.reviewed_by,
        "reviewedComment": getattr(l, "reviewed_comment", None),
        "approvedAt": getattr(l, "approved_at", None),
        "createdAt": l.created_at,
        "updatedAt": getattr(l, "updated_at", None),
    }


def _serialize_salary_structure(s: SalaryStructure, employee_name: str | None = None) -> dict[str, Any]:
    return {
        "id": s.id,
        "tenantId": s.tenant_id,
        "organizationId": s.organization_id,
        "employeeId": s.employee_id,
        "employeeName": employee_name or s.employee_id,
        "department": s.department or "",
        "location": s.location or "",
        "grade": s.grade or "",
        "effectiveFrom": s.effective_from,
        "effectiveTo": s.effective_to,
        "annualCtc": _d(s.annual_ctc),
        "monthlyCtc": _d(s.monthly_ctc),
        "basicSalary": _d(s.basic_salary),
        "hra": _d(s.hra),
        "da": _d(s.da),
        "specialAllowance": _d(s.special_allowance),
        "conveyanceAllowance": _d(s.conveyance_allowance),
        "medicalAllowance": _d(s.medical_allowance),
        "otherAllowances": _d(s.other_allowances),
        "grossSalary": _d(s.gross_salary),
        "employeePf": _d(s.employee_pf),
        "employerPf": _d(s.employer_pf),
        "gratuity": _d(s.gratuity),
        "insurance": _d(s.insurance),
        "professionalTax": _d(s.professional_tax),
        "tds": _d(s.tds),
        "otherDeductions": _d(s.other_deductions),
        "netSalary": _d(s.net_salary),
        "pfApplicable": bool(s.pf_applicable),
        "ptApplicable": bool(s.pt_applicable),
        "pfOnActual": bool(s.pf_on_actual),
        "status": s.status,
        "notes": s.notes or "",
        "createdBy": s.created_by,
        "updatedBy": s.updated_by,
        "createdAt": s.created_at,
        "updatedAt": s.updated_at,
    }


def _serialize_benefit_assignment(b: EmployeeBenefitAssignment) -> dict[str, Any]:
    return {
        "id": b.id,
        "employeeId": b.employee_id,
        "benefitKey": b.benefit_key,
        "benefitName": b.benefit_name,
        "category": b.category,
        "amount": _d(b.amount),
        "isTaxable": bool(b.is_taxable),
        "effectiveFrom": b.effective_from,
        "effectiveTo": b.effective_to,
        "status": b.status,
        "notes": b.notes or "",
        "assignedBy": b.assigned_by,
        "createdAt": b.created_at,
        "updatedAt": b.updated_at,
    }


def _serialize_bonus_batch(b: BonusBatch, items: list[BonusItem]) -> dict[str, Any]:
    return {
        "id": b.id,
        "name": b.name,
        "type": b.bonus_type,
        "bonusType": b.bonus_type,
        "reason": b.reason or "",
        "payCycle": b.pay_cycle,
        "amountMode": b.amount_mode,
        "fixedAmount": _d(b.fixed_amount),
        "paymentTiming": b.payment_timing,
        "paymentDate": b.payment_date,
        "totalAmount": _d(b.total_amount),
        "totalTds": _d(b.total_tds),
        "totalNet": _d(b.total_net),
        "status": b.status,
        "payrollRunId": b.payroll_run_id,
        "createdBy": b.created_by,
        "reviewedBy": b.reviewed_by,
        "reviewedAt": b.reviewed_at,
        "reviewComment": b.review_comment,
        "items": [
            {
                "id": i.id,
                "employeeId": i.employee_id,
                "employeeName": i.employee_name or i.employee_id,
                "department": i.department or "",
                "basic": _d(i.basic_amount),
                "amount": _d(i.amount),
                "tds": _d(i.tds_amount),
                "net": _d(i.net_amount),
            }
            for i in items
        ],
        "createdAt": b.created_at,
        "updatedAt": b.updated_at,
    }


def _serialize_reimbursement(r: Reimbursement, attachments: list[ReimbursementAttachment] | None = None) -> dict[str, Any]:
    return {
        "id": r.id,
        "employeeId": r.employee_id,
        "employeeName": r.employee_name or r.employee_id,
        "department": r.department or "",
        "category": r.category,
        "title": r.title,
        "description": r.description or "",
        "expenseDate": r.expense_date,
        "payPeriod": r.pay_period,
        "amount": _d(r.amount),
        "currency": r.currency,
        "status": r.status,
        "includeInPayroll": bool(r.include_in_payroll),
        "payrollRunId": r.payroll_run_id,
        "managerReviewedBy": r.manager_reviewed_by,
        "managerReviewedAt": r.manager_reviewed_at,
        "hrReviewedBy": r.hr_reviewed_by,
        "hrReviewedAt": r.hr_reviewed_at,
        "rejectionReason": r.rejection_reason,
        "paidAt": r.paid_at,
        "paymentReference": r.payment_reference,
        "attachments": [
            {
                "id": a.id,
                "fileName": a.file_name,
                "mimeType": a.mime_type,
                "fileSize": a.file_size,
                "uploadedBy": a.uploaded_by,
                "createdAt": a.created_at,
            }
            for a in (attachments or [])
        ],
        "createdBy": r.created_by,
        "updatedBy": r.updated_by,
        "createdAt": r.created_at,
        "updatedAt": r.updated_at,
    }


# ============================================================
# REQUEST SCHEMAS
# ============================================================


class SalaryStructureCreate(BaseModel):
    employeeId: str = Field(..., min_length=1)
    department: str | None = None
    location: str | None = None
    grade: str | None = None
    effectiveFrom: str = Field(..., min_length=8)
    effectiveTo: str | None = None
    annualCtc: float = Field(..., gt=0)
    da: float = Field(default=0, ge=0)
    medicalAllowance: float = Field(default=0, ge=0)
    otherAllowances: float = Field(default=0, ge=0)
    otherDeductions: float = Field(default=0, ge=0)
    pfApplicable: bool = True
    ptApplicable: bool = True
    pfOnActual: bool = False
    status: str = "Active"
    notes: str | None = None
    policyOverrides: dict[str, Any] | None = None


class SalaryStructureStatusUpdate(BaseModel):
    status: str = Field(..., min_length=3)
    effectiveTo: str | None = None


class PayrollRunCreate(BaseModel):
    payPeriod: str = Field(..., min_length=3)
    status: str = "processed"
    employeeCount: int = 0
    totalGross: float = 0.0
    totalDeductions: float = 0.0
    totalNet: float = 0.0


class PayrollCalculateRequest(BaseModel):
    payPeriod: str = Field(..., min_length=3, examples=["November 2026"])
    employeeIds: list[str] | None = Field(default=None, examples=[None])
    policyOverrides: dict[str, Any] | None = Field(default=None, examples=[None])
    generatePayslips: bool = True
    allowRecalculate: bool = True


class PayrollRunStatusUpdate(BaseModel):
    status: str = Field(..., min_length=3)
    comment: str | None = None
    paymentReference: str | None = None


class PayslipCreate(BaseModel):
    payrollRunId: str | None = None
    employeeId: str = Field(..., min_length=1)
    employeeName: str | None = None
    payPeriod: str = Field(..., min_length=3)
    grossSalary: float = 0.0
    totalDeductions: float = 0.0
    netSalary: float = 0.0
    status: str = "Processed"
    breakdown: dict[str, Any] | None = None


class LopCreate(BaseModel):
    employeeId: str = Field(..., min_length=1)
    employeeName: str | None = None
    department: str | None = None
    payrollMonth: str = Field(..., min_length=3)
    fromDate: str = Field(..., min_length=8)
    toDate: str = Field(..., min_length=8)
    days: float = Field(default=1.0, gt=0)
    lopType: str = "Full Day"
    reason: str | None = None
    remarks: str | None = None
    dailyRate: float | None = None
    deductionAmount: float | None = None
    directApprove: bool = False


class LopUpdate(BaseModel):
    status: str = Field(..., min_length=3)
    comment: str | None = None


class BenefitsUpdate(BaseModel):
    companyId: str = "NEX-IND"
    activeKeys: list[str]


class BenefitAssignmentCreate(BaseModel):
    employeeId: str = Field(..., min_length=1)
    benefitKey: str = Field(..., min_length=1)
    benefitName: str = Field(..., min_length=1)
    category: str = "Benefit"
    amount: float = Field(default=0, ge=0)
    isTaxable: bool = False
    effectiveFrom: str = Field(..., min_length=8)
    effectiveTo: str | None = None
    notes: str | None = None


class BenefitAssignmentUpdate(BaseModel):
    amount: float | None = Field(default=None, ge=0)
    status: str | None = None
    effectiveTo: str | None = None
    notes: str | None = None


class BonusItemInput(BaseModel):
    employeeId: str = Field(..., min_length=1)
    amount: float = Field(..., ge=0)
    tdsRatePercent: float = Field(default=10.0, ge=0, le=50)


class BonusBatchCreate(BaseModel):
    name: str = Field(..., min_length=2)
    bonusType: str = "Performance"
    reason: str | None = None
    payCycle: str = Field(..., min_length=3)
    amountMode: str = "fixed"
    fixedAmount: float = Field(default=0, ge=0)
    paymentTiming: str = "payroll"
    paymentDate: str | None = None
    items: list[BonusItemInput] = Field(..., min_length=1)
    status: str = "Draft"


class BonusStatusUpdate(BaseModel):
    status: str = Field(..., min_length=3)
    comment: str | None = None


class ReimbursementAttachmentInput(BaseModel):
    fileName: str = Field(..., min_length=1)
    mimeType: str | None = None
    dataBase64: str | None = None


class ReimbursementCreate(BaseModel):
    category: str = "General"
    title: str = Field(..., min_length=2)
    description: str | None = None
    expenseDate: str = Field(..., min_length=8)
    payPeriod: str | None = None
    amount: float = Field(..., gt=0)
    currency: str = "INR"
    includeInPayroll: bool = True
    attachments: list[ReimbursementAttachmentInput] = []


class ReimbursementUpdate(BaseModel):
    category: str | None = None
    title: str | None = None
    description: str | None = None
    expenseDate: str | None = None
    payPeriod: str | None = None
    amount: float | None = Field(default=None, gt=0)
    includeInPayroll: bool | None = None


class ReimbursementStatusUpdate(BaseModel):
    status: str = Field(..., min_length=3)
    reason: str | None = None
    paymentReference: str | None = None


# ============================================================
# 1. SALARY STRUCTURES
# ============================================================


@router.get("/payroll/salary-structures")
def list_salary_structures(
    employeeId: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _deny_it_admin_salary(user)
    tenant_id = require_verified_tenant_context(db, user)
    stmt = select(SalaryStructure).where(SalaryStructure.tenant_id == tenant_id)
    role = _role(user)
    if role not in _PAYROLL_ADMIN_ROLES:
        # Non-HR users may only view their own salary structure
        stmt = stmt.where(SalaryStructure.employee_id == user.employee_id)
    else:
        if employeeId:
            stmt = stmt.where(SalaryStructure.employee_id == employeeId.strip())
        if role != "SUPER_ADMIN":
            platform_ids = select(Employee.id).where(func.upper(func.trim(Employee.role)) == "SUPER_ADMIN")
            stmt = stmt.where(~SalaryStructure.employee_id.in_(platform_ids))
    if status_filter:
        stmt = stmt.where(SalaryStructure.status == status_filter.strip())
    rows = db.scalars(stmt.order_by(SalaryStructure.effective_from.desc(), SalaryStructure.created_at.desc())).all()
    emp_ids = {r.employee_id for r in rows}
    emp_names = {
        e.id: e.name for e in db.scalars(select(Employee).where(Employee.id.in_(emp_ids))).all()
    } if emp_ids else {}
    return {
        "count": len(rows),
        "data": [_serialize_salary_structure(r, emp_names.get(r.employee_id)) for r in rows],
    }


@router.get("/payroll/salary-structures/{structure_id}")
def get_salary_structure(
    structure_id: str,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _deny_it_admin_salary(user)
    tenant_id = require_verified_tenant_context(db, user)
    rec = db.get(SalaryStructure, structure_id)
    if not rec or rec.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Salary structure not found.")
    if _role(user) not in _PAYROLL_ADMIN_ROLES and rec.employee_id != user.employee_id:
        raise AppError(status.HTTP_403_FORBIDDEN, "You can only access your own salary structure.")
    emp = db.get(Employee, rec.employee_id)
    return {"success": True, "data": _serialize_salary_structure(rec, emp.name if emp else None)}


@router.get("/payroll/employees/{employee_id}/salary-structure")
def get_employee_active_salary_structure(
    employee_id: str,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _deny_it_admin_salary(user)
    tenant_id = require_verified_tenant_context(db, user)
    emp_id = employee_id.strip()
    if _role(user) not in _PAYROLL_ADMIN_ROLES and emp_id != user.employee_id:
        raise AppError(status.HTTP_403_FORBIDDEN, "You can only access your own salary structure.")
    _require_tenant_employee(db, tenant_id, emp_id)
    rows = db.scalars(
        select(SalaryStructure)
        .where(SalaryStructure.tenant_id == tenant_id, SalaryStructure.employee_id == emp_id)
        .order_by(SalaryStructure.effective_from.desc(), SalaryStructure.created_at.desc())
    ).all()
    active = next((r for r in rows if r.status == "Active"), None)
    emp = db.get(Employee, emp_id)
    return {
        "success": True,
        "data": _serialize_salary_structure(active, emp.name if emp else None) if active else None,
        "history": [_serialize_salary_structure(r, emp.name if emp else None) for r in rows],
    }


@router.post("/payroll/salary-structures", status_code=status.HTTP_201_CREATED)
def create_salary_structure(
    payload: SalaryStructureCreate,
    user: CurrentUser = Depends(require_payroll_admin),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    emp = _require_tenant_employee(db, tenant_id, payload.employeeId)
    if (emp.role or "").strip().upper() == "SUPER_ADMIN":
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "Super Admin platform accounts cannot be assigned an employee salary structure.",
        )
    if payload.effectiveTo and payload.effectiveTo < payload.effectiveFrom:
        raise AppError(status.HTTP_400_BAD_REQUEST, "effectiveTo cannot be before effectiveFrom.")

    target_status = payload.status.strip().title()
    if target_status not in {"Active", "Draft", "Inactive", "Archived"}:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Invalid status.")

    if target_status == "Active":
        existing_active = db.scalars(
            select(SalaryStructure).where(
                SalaryStructure.tenant_id == tenant_id,
                SalaryStructure.employee_id == emp.id,
                SalaryStructure.status == "Active",
            )
        ).all()
        for ex in existing_active:
            if date_ranges_overlap(payload.effectiveFrom, payload.effectiveTo, ex.effective_from, ex.effective_to):
                raise AppError(
                    status.HTTP_409_CONFLICT,
                    f"Overlapping active salary structure already exists ({ex.id}: {ex.effective_from} to {ex.effective_to or 'open'}).",
                )

    calc = compute_salary_structure_from_ctc(
        q2(payload.annualCtc),
        pf_applicable=payload.pfApplicable,
        pt_applicable=payload.ptApplicable,
        pf_on_actual=payload.pfOnActual,
        da=q2(payload.da),
        medical_allowance=q2(payload.medicalAllowance),
        other_allowances=q2(payload.otherAllowances),
        other_deductions=q2(payload.otherDeductions),
        policy_overrides=payload.policyOverrides,
    )
    now = now_iso()
    rec = SalaryStructure(
        id=f"SAL_{secrets.token_hex(4)}",
        tenant_id=tenant_id,
        organization_id=emp.organization_id,
        employee_id=emp.id,
        department=payload.department or emp.department,
        location=payload.location,
        grade=payload.grade,
        effective_from=payload.effectiveFrom.strip(),
        effective_to=payload.effectiveTo.strip() if payload.effectiveTo else None,
        pf_applicable=payload.pfApplicable,
        pt_applicable=payload.ptApplicable,
        pf_on_actual=payload.pfOnActual,
        status=target_status,
        notes=payload.notes,
        created_by=user.employee_id,
        updated_by=user.employee_id,
        created_at=now,
        updated_at=now,
        **calc,
    )
    db.add(rec)
    record_payroll_audit(
        db,
        action="SALARY_STRUCTURE_CREATED",
        actor_id=user.employee_id,
        actor_name=user.email,
        actor_role=user.role,
        target_id=rec.id,
        target_name=emp.name,
        details={"employeeId": emp.id, "annualCtc": float(calc["annual_ctc"]), "effectiveFrom": rec.effective_from},
    )
    db.commit()
    return {"success": True, "id": rec.id, "data": _serialize_salary_structure(rec, emp.name)}


@router.put("/payroll/salary-structures/{structure_id}")
def update_salary_structure(
    structure_id: str,
    payload: SalaryStructureCreate,
    user: CurrentUser = Depends(require_payroll_admin),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    rec = db.get(SalaryStructure, structure_id)
    if not rec or rec.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Salary structure not found.")
    emp = _require_tenant_employee(db, tenant_id, rec.employee_id)
    if payload.effectiveTo and payload.effectiveTo < payload.effectiveFrom:
        raise AppError(status.HTTP_400_BAD_REQUEST, "effectiveTo cannot be before effectiveFrom.")

    if rec.status == "Active":
        others = db.scalars(
            select(SalaryStructure).where(
                SalaryStructure.tenant_id == tenant_id,
                SalaryStructure.employee_id == rec.employee_id,
                SalaryStructure.status == "Active",
                SalaryStructure.id != rec.id,
            )
        ).all()
        for ex in others:
            if date_ranges_overlap(payload.effectiveFrom, payload.effectiveTo, ex.effective_from, ex.effective_to):
                raise AppError(status.HTTP_409_CONFLICT, "Updated dates overlap with another active salary structure.")

    calc = compute_salary_structure_from_ctc(
        q2(payload.annualCtc),
        pf_applicable=payload.pfApplicable,
        pt_applicable=payload.ptApplicable,
        pf_on_actual=payload.pfOnActual,
        da=q2(payload.da),
        medical_allowance=q2(payload.medicalAllowance),
        other_allowances=q2(payload.otherAllowances),
        other_deductions=q2(payload.otherDeductions),
        policy_overrides=payload.policyOverrides,
    )
    for k, v in calc.items():
        setattr(rec, k, v)
    rec.department = payload.department or emp.department
    rec.location = payload.location
    rec.grade = payload.grade
    rec.effective_from = payload.effectiveFrom.strip()
    rec.effective_to = payload.effectiveTo.strip() if payload.effectiveTo else None
    rec.pf_applicable = payload.pfApplicable
    rec.pt_applicable = payload.ptApplicable
    rec.pf_on_actual = payload.pfOnActual
    rec.notes = payload.notes
    rec.updated_by = user.employee_id
    rec.updated_at = now_iso()

    record_payroll_audit(
        db,
        action="SALARY_STRUCTURE_UPDATED",
        actor_id=user.employee_id,
        actor_name=user.email,
        actor_role=user.role,
        target_id=rec.id,
        target_name=emp.name,
        details={"annualCtc": float(calc["annual_ctc"])},
    )
    db.commit()
    return {"success": True, "data": _serialize_salary_structure(rec, emp.name)}


@router.patch("/payroll/salary-structures/{structure_id}/status")
def update_salary_structure_status(
    structure_id: str,
    payload: SalaryStructureStatusUpdate,
    user: CurrentUser = Depends(require_payroll_admin),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    rec = db.get(SalaryStructure, structure_id)
    if not rec or rec.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Salary structure not found.")
    next_status = payload.status.strip().title()
    if next_status not in {"Active", "Inactive", "Archived", "Draft"}:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Invalid salary structure status.")
    if next_status == "Active":
        others = db.scalars(
            select(SalaryStructure).where(
                SalaryStructure.tenant_id == tenant_id,
                SalaryStructure.employee_id == rec.employee_id,
                SalaryStructure.status == "Active",
                SalaryStructure.id != rec.id,
            )
        ).all()
        eff_to = payload.effectiveTo or rec.effective_to
        for ex in others:
            if date_ranges_overlap(rec.effective_from, eff_to, ex.effective_from, ex.effective_to):
                raise AppError(status.HTTP_409_CONFLICT, "Activating this structure overlaps another active structure.")
    rec.status = next_status
    if payload.effectiveTo is not None:
        rec.effective_to = payload.effectiveTo.strip() or None
    rec.updated_by = user.employee_id
    rec.updated_at = now_iso()
    record_payroll_audit(
        db,
        action="SALARY_STRUCTURE_STATUS_CHANGED",
        actor_id=user.employee_id,
        actor_name=user.email,
        actor_role=user.role,
        target_id=rec.id,
        target_name=rec.employee_id,
        details={"status": next_status},
    )
    db.commit()
    return {"success": True, "data": _serialize_salary_structure(rec)}


# ============================================================
# 2. PAYROLL RUNS, SERVER-SIDE CALCULATION & LIFECYCLE
# ============================================================


def _period_date_bounds(pay_period: str) -> tuple[str, str] | None:
    """Parse 'Month YYYY' into ('YYYY-MM-01', 'YYYY-MM-DD') ISO bounds for effective-date matching."""
    text = normalize_pay_period(pay_period)
    for fmt in ("%B %Y", "%b %Y"):
        try:
            dt = datetime.strptime(text, fmt)
            last_day = calendar.monthrange(dt.year, dt.month)[1]
            return f"{dt.year:04d}-{dt.month:02d}-01", f"{dt.year:04d}-{dt.month:02d}-{last_day:02d}"
        except ValueError:
            continue
    return None


@router.get("/payroll/runs")
def list_payroll_runs(
    payPeriod: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _deny_it_admin_salary(user)
    if _role(user) not in _PAYROLL_ADMIN_ROLES:
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "Access denied. Payroll runs are restricted to HR and Admin roles.",
        )
    tenant_id = require_verified_tenant_context(db, user)
    accessible_ids = _payroll_employee_ids(db, user)
    run_ids = select(PayslipRecord.payroll_run_id).where(
        PayslipRecord.employee_id.in_(accessible_ids),
        PayslipRecord.payroll_run_id.is_not(None),
    )
    stmt = select(PayrollRun).where((PayrollRun.tenant_id == tenant_id) | (PayrollRun.id.in_(run_ids)))
    if payPeriod and payPeriod.strip():
        stmt = stmt.where(func.lower(func.trim(PayrollRun.pay_period)).in_(pay_period_variants(payPeriod)))
    if status_filter and status_filter.strip() and status_filter.strip().upper() != "ALL":
        stmt = stmt.where(func.lower(func.trim(PayrollRun.status)) == status_filter.strip().lower())
    rows = db.scalars(stmt.order_by(PayrollRun.created_at.desc())).all()
    run_ids_list = [r.id for r in rows]
    mgr_reviews = _latest_manager_review_map(db, run_ids_list)
    items_by_run: dict[str, list[PayrollRunItem]] = {}
    if run_ids_list:
        for it in db.scalars(
            select(PayrollRunItem).where(PayrollRunItem.payroll_run_id.in_(run_ids_list))
        ).all():
            items_by_run.setdefault(it.payroll_run_id, []).append(it)

    data = []
    for r in rows:
        item = _serialize_run(r)
        mr = mgr_reviews.get(r.id)
        item["managerReview"] = mr
        item["managerApprovalStatus"] = mr.get("status") if mr else "Pending"
        if item["status"] in {"Approved", "Processing", "Locked", "Paid"}:
            item["adminApprovalStatus"] = "Approved"
        elif item["status"] == "Rejected" and getattr(r, "rejected_by", None) and not (mr and mr.get("status") == "Rejected"):
            item["adminApprovalStatus"] = "Rejected"
        else:
            item["adminApprovalStatus"] = "Pending"

        if item["status"] == "Pending Approval" and mr and mr.get("status") == "Approved":
            item["nextStage"] = "Admin Final Approval"
        elif item["status"] == "Pending Approval":
            item["nextStage"] = "Manager Review"
        elif item["status"] == "Approved":
            item["nextStage"] = "HR Deposit"
        elif item["status"] == "Processing":
            item["nextStage"] = "Payment Confirmation"
        else:
            item["nextStage"] = item["status"]

        if item["status"] == "Paid":
            item["paymentStatus"] = "Paid"
        elif item["status"] == "Processing":
            item["paymentStatus"] = "Processing"
        elif item["status"] == "Approved":
            item["paymentStatus"] = "Eligible for Deposit"
        elif item["status"] == "Rejected":
            item["paymentStatus"] = "Rejected"
        else:
            item["paymentStatus"] = "Pending Approval"

        run_items = items_by_run.get(r.id, [])
        dept_map: dict[str, dict[str, Any]] = {}
        for it in run_items:
            dname = (it.department or "Unassigned").strip() or "Unassigned"
            bucket = dept_map.setdefault(
                dname,
                {
                    "department": dname,
                    "employeeCount": 0,
                    "payPeriod": item["payPeriod"],
                    "workingDays": 30,
                    "paidDays": 0.0,
                    "grossSalary": 0.0,
                    "totalDeductions": 0.0,
                    "netSalary": 0.0,
                    "status": item["status"],
                },
            )
            bucket["employeeCount"] += 1
            bucket["paidDays"] = round(bucket["paidDays"] + max(0.0, 30.0 - float(it.lop_days or 0)), 2)
            bucket["grossSalary"] = round(bucket["grossSalary"] + float(it.gross_salary or 0), 2)
            bucket["totalDeductions"] = round(bucket["totalDeductions"] + float(it.total_deductions or 0), 2)
            bucket["netSalary"] = round(bucket["netSalary"] + float(it.net_salary or 0), 2)
        if dept_map:
            item["departmentSummaries"] = [dept_map[k] for k in sorted(dept_map.keys())]
        elif (r.employee_count or 0) > 0:
            # Legacy run stored without payroll_run_items rows: preserve persisted aggregate totals without fabricating per-employee data
            item["departmentSummaries"] = [
                {
                    "department": "All Departments (Run Totals)",
                    "employeeCount": int(r.employee_count or 0),
                    "payPeriod": item["payPeriod"],
                    "workingDays": 30,
                    "paidDays": float(r.employee_count or 0) * 30.0,
                    "grossSalary": _d(r.total_gross),
                    "totalDeductions": _d(r.total_deductions),
                    "netSalary": _d(r.total_net),
                    "status": item["status"],
                }
            ]
        else:
            item["departmentSummaries"] = []
        data.append(item)
    return {"count": len(data), "data": data}


@router.get("/payroll/runs/{run_id}")
def get_payroll_run_detail(
    run_id: str,
    user: CurrentUser = Depends(require_hr),
    db: Session = Depends(get_db),
):
    if _role(user) not in _PAYROLL_ADMIN_ROLES:
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "Access denied. Individual employee payroll breakdowns are restricted to HR and Admin roles.",
        )
    tenant_id = require_verified_tenant_context(db, user)
    run = db.get(PayrollRun, run_id)
    if not run or run.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Payroll run not found.")
    items = db.scalars(
        select(PayrollRunItem).where(PayrollRunItem.payroll_run_id == run.id).order_by(PayrollRunItem.employee_id.asc())
    ).all()
    return {"success": True, "data": _serialize_run(run, list(items))}


# ============================================================
# 2B. DEPARTMENT-WISE PAYROLL SUMMARY & MANAGER REVIEW
#     (Zero schema changes; strictly aggregates by department —
#      NEVER exposes individual employee salary details.)
# ============================================================

_DEPT_SUMMARY_ALLOWED_ROLES = {"SUPER_ADMIN", "ADMIN", "HR", "HR_ADMIN", "MANAGER"}


class ManagerPayrollReviewRequest(BaseModel):
    action: str = Field(..., min_length=4)  # "approve" | "reject"
    comment: str | None = None


def _period_sort_key(pay_period_str: str) -> tuple[int, int]:
    """Return (year, month_index) for sorting 'Month YYYY' chronologically."""
    norm = normalize_pay_period(pay_period_str)
    for fmt in ("%B %Y", "%b %Y"):
        try:
            dt = datetime.strptime(norm, fmt)
            return (dt.year, dt.month)
        except ValueError:
            continue
    return (0, 0)


def _financial_year_for_period(pay_period_str: str) -> int:
    """Indian Financial Year (Apr–Mar): Apr 2026..Mar 2027 -> FY start year 2026."""
    yr, mo = _period_sort_key(pay_period_str)
    if yr == 0:
        now_dt = datetime.utcnow()
        return now_dt.year if now_dt.month >= 4 else now_dt.year - 1
    return yr if mo >= 4 else yr - 1


def _latest_manager_review_map(db: Session, run_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Read latest Manager approval/rejection AuditEvent per payroll run."""
    if not run_ids:
        return {}
    events = db.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.entity_id.in_(run_ids),
            AuditEvent.category == "Payroll",
            AuditEvent.action.in_(["PAYROLL_MANAGER_APPROVED", "PAYROLL_MANAGER_REJECTED"]),
        )
        .order_by(AuditEvent.created_at.desc())
    ).all()
    out: dict[str, dict[str, Any]] = {}
    for ev in events:
        if ev.entity_id in out:
            continue
        try:
            details = json.loads(ev.details_json or "{}")
        except Exception:
            details = {}
        out[ev.entity_id] = {
            "status": "Approved" if ev.action == "PAYROLL_MANAGER_APPROVED" else "Rejected",
            "actorId": ev.actor_id,
            "actorName": ev.actor_name,
            "comment": details.get("comment") or "",
            "reviewedAt": ev.created_at,
        }
    return out


def _manager_display_status(run_status: str, mgr_review: dict[str, Any] | None) -> str:
    st = payroll_status(run_status)
    if st in {"Approved", "Locked", "Paid"}:
        return st
    if st == "Rejected":
        return "Rejected"
    if st == "Pending Approval":
        if mgr_review and mgr_review.get("status") == "Approved":
            return "Manager Approved"
        return "Pending"
    return st


@router.get("/payroll/department-summary")
def get_department_payroll_summary(
    payPeriod: str | None = Query(default=None),
    financialYear: int | None = Query(default=None),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    """Tenant-isolated department-wise payroll aggregation & Manager approval requests.

    Strictly omits individual employee IDs, names, and salaries so Managers only see
    department-level payroll expenditure and HR-submitted approval requests.
    """
    _deny_it_admin_salary(user)
    if _role(user) not in _DEPT_SUMMARY_ALLOWED_ROLES:
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "Access denied. Department payroll summary is restricted to Manager, HR, and Admin roles.",
        )

    tenant_id = require_verified_tenant_context(db, user)
    runs = list(
        db.scalars(
            select(PayrollRun)
            .where(PayrollRun.tenant_id == tenant_id)
            .order_by(PayrollRun.created_at.desc())
        ).all()
    )

    run_ids = [r.id for r in runs]
    mgr_reviews = _latest_manager_review_map(db, run_ids)

    items_by_run: dict[str, list[PayrollRunItem]] = {}
    if run_ids:
        for it in db.scalars(
            select(PayrollRunItem).where(PayrollRunItem.payroll_run_id.in_(run_ids))
        ).all():
            items_by_run.setdefault(it.payroll_run_id, []).append(it)

    def _aggregate_departments(run: PayrollRun, display_status: str) -> list[dict[str, Any]]:
        norm_period = normalize_pay_period(run.pay_period)
        run_items = items_by_run.get(run.id, [])
        def _payment_status_for_run(run_st: str) -> str:
            if run_st == "Paid":
                return "Paid"
            if run_st == "Rejected":
                return "Not Payable"
            return "Pending Payment"

        pay_st = _payment_status_for_run(payroll_status(run.status))
        if not run_items:
            # Older runs created without item rows: expose only the aggregate run total under Organization Total
            if float(run.total_gross or 0) == 0 and float(run.total_net or 0) == 0:
                return []
            net_val = q2(run.total_net)
            paid_val = net_val if pay_st == "Paid" else ZERO
            return [
                {
                    "runId": run.id,
                    "department": "Organization Total",
                    "payPeriod": norm_period,
                    "grossPayroll": _d(run.total_gross),
                    "totalDeductions": _d(run.total_deductions),
                    "netPayroll": float(net_val),
                    "paidAmount": float(paid_val),
                    "remainingAmount": float(max(ZERO, net_val - paid_val)),
                    "paymentStatus": pay_st,
                    "paymentDate": getattr(run, "paid_at", None) if pay_st == "Paid" else None,
                    "approvalStatus": display_status,
                }
            ]
        grouped: dict[str, dict[str, Decimal]] = {}
        for it in run_items:
            dept = (it.department or "").strip() or "Unassigned"
            bucket = grouped.setdefault(dept, {"gross": ZERO, "deductions": ZERO, "net": ZERO, "paid": ZERO})
            item_net = q2(it.net_salary)
            bucket["gross"] += q2(it.gross_salary)
            bucket["deductions"] += q2(it.total_deductions)
            bucket["net"] += item_net
            # Actual payment strictly based on Paid status (Approved != Paid)
            if pay_st == "Paid" or payroll_status(it.status) == "Paid":
                bucket["paid"] += item_net
        return [
            {
                "runId": run.id,
                "department": dept,
                "payPeriod": norm_period,
                "grossPayroll": float(q2(vals["gross"])),
                "totalDeductions": float(q2(vals["deductions"])),
                "netPayroll": float(q2(vals["net"])),
                "paidAmount": float(q2(vals["paid"])),
                "remainingAmount": float(max(ZERO, q2(vals["net"] - vals["paid"]))),
                "paymentStatus": "Paid" if vals["paid"] >= vals["net"] and vals["net"] > ZERO else ("Partially Paid" if vals["paid"] > ZERO else pay_st),
                "paymentDate": getattr(run, "paid_at", None) if vals["paid"] > ZERO else None,
                "approvalStatus": display_status,
            }
            for dept, vals in sorted(grouped.items(), key=lambda kv: kv[0].lower())
        ]

    # Sort runs newest period first
    runs_sorted = sorted(runs, key=lambda r: _period_sort_key(r.pay_period), reverse=True)
    available_periods = list(dict.fromkeys(normalize_pay_period(r.pay_period) for r in runs_sorted))

    selected_period = (
        normalize_pay_period(payPeriod)
        if (payPeriod and payPeriod.strip())
        else (available_periods[0] if available_periods else "")
    )
    target_fy = (
        int(financialYear)
        if financialYear is not None
        else (_financial_year_for_period(selected_period) if selected_period else _financial_year_for_period(""))
    )

    pending_requests: list[dict[str, Any]] = []
    history: list[dict[str, Any]] = []
    fy_total_gross = ZERO
    fy_total_deductions = ZERO
    fy_total_net = ZERO
    approved_run_count = 0
    all_depts: set[str] = set()
    selected_period_depts: list[dict[str, Any]] = []
    selected_period_gross = ZERO
    selected_period_ded = ZERO
    selected_period_net = ZERO

    for r in runs_sorted:
        st = payroll_status(r.status)
        norm_period = normalize_pay_period(r.pay_period)
        mgr_rev = mgr_reviews.get(r.id)
        display_status = _manager_display_status(r.status, mgr_rev)
        dept_rows = _aggregate_departments(r, display_status)
        for dr in dept_rows:
            all_depts.add(dr["department"])

        # Pending Approval Requests: ONLY runs explicitly submitted by HR and NOT yet approved by Manager
        if st == "Pending Approval" and not (mgr_rev and mgr_rev.get("status") == "Approved"):
            pending_requests.append(
                {
                    "runId": r.id,
                    "payPeriod": norm_period,
                    "status": "Pending",
                    "rawStatus": st,
                    "submittedBy": getattr(r, "submitted_by", None),
                    "submittedAt": getattr(r, "submitted_at", None),
                    "totalGross": _d(r.total_gross),
                    "totalDeductions": _d(r.total_deductions),
                    "totalNet": _d(r.total_net),
                    "departmentCount": len(dept_rows),
                    "departments": dept_rows,
                }
            )

        if st in {"Approved", "Locked", "Paid"}:
            approved_run_count += 1

        if _financial_year_for_period(norm_period) == target_fy:
            fy_total_gross += q2(r.total_gross)
            fy_total_deductions += q2(r.total_deductions)
            fy_total_net += q2(r.total_net)

        if selected_period and norm_period.lower() == selected_period.lower():
            selected_period_depts.extend(dept_rows)
            selected_period_gross += q2(r.total_gross)
            selected_period_ded += q2(r.total_deductions)
            selected_period_net += q2(r.total_net)

        history.append(
            {
                "runId": r.id,
                "payPeriod": norm_period,
                "status": display_status,
                "rawStatus": st,
                "paymentStatus": "Paid" if st == "Paid" else ("Not Payable" if st == "Rejected" else "Pending Payment"),
                "paymentDate": getattr(r, "paid_at", None) if st == "Paid" else None,
                "totalGross": _d(r.total_gross),
                "totalDeductions": _d(r.total_deductions),
                "totalNet": _d(r.total_net),
                "paidAmount": _d(r.total_net) if st == "Paid" else 0.0,
                "remainingAmount": 0.0 if st == "Paid" else _d(r.total_net),
                "submittedAt": getattr(r, "submitted_at", None),
                "approvedAt": getattr(r, "approved_at", None),
                "rejectedAt": getattr(r, "rejected_at", None),
                "rejectionReason": getattr(r, "rejection_reason", None),
                "managerReview": mgr_rev,
                "departments": dept_rows,
            }
        )

    # Department-wise Active Salary Structure aggregation (no individual employee exposure)
    sal_rows = db.scalars(
        select(SalaryStructure).where(
            SalaryStructure.tenant_id == tenant_id,
            SalaryStructure.status == "Active",
        )
    ).all()
    sal_grouped: dict[str, dict[str, Any]] = {}
    for s in sal_rows:
        dept_name = (s.department or "").strip() or "Unassigned"
        b = sal_grouped.setdefault(
            dept_name,
            {
                "department": dept_name,
                "activeStructureCount": 0,
                "basic": ZERO,
                "gross": ZERO,
                "deductions": ZERO,
                "net": ZERO,
            },
        )
        b["activeStructureCount"] += 1
        b["basic"] += q2(s.basic_salary)
        b["gross"] += q2(s.gross_salary)
        b["deductions"] += q2(s.employee_pf) + q2(s.professional_tax) + q2(s.tds) + q2(s.other_deductions)
        b["net"] += q2(s.net_salary)

    department_salary_structures = [
        {
            "department": d_name,
            "activeStructureCount": vals["activeStructureCount"],
            "totalMonthlyBasic": float(q2(vals["basic"])),
            "totalMonthlyGross": float(q2(vals["gross"])),
            "totalMonthlyDeductions": float(q2(vals["deductions"])),
            "totalMonthlyNet": float(q2(vals["net"])),
        }
        for d_name, vals in sorted(sal_grouped.items(), key=lambda kv: kv[0].lower())
    ]

    # Trend sorted chronologically (oldest -> newest) for charting
    trend = [
        {
            "payPeriod": h["payPeriod"],
            "grossPayroll": h["totalGross"],
            "totalDeductions": h["totalDeductions"],
            "netPayroll": h["totalNet"],
            "status": h["status"],
        }
        for h in reversed(history)
    ]

    return {
        "success": True,
        "selectedPeriod": selected_period,
        "financialYear": f"FY {target_fy}-{str(target_fy + 1)[-2:]}",
        "financialYearStart": target_fy,
        "availablePeriods": available_periods,
        "summary": {
            "totalMonthlyGross": float(q2(selected_period_gross)),
            "totalMonthlyDeductions": float(q2(selected_period_ded)),
            "totalMonthlyNet": float(q2(selected_period_net)),
            "totalDepartments": len(all_depts),
            "pendingApprovals": len(pending_requests),
            "approvedRuns": approved_run_count,
            "fyTotalGross": float(q2(fy_total_gross)),
            "fyTotalDeductions": float(q2(fy_total_deductions)),
            "fyTotalNet": float(q2(fy_total_net)),
            "companyRevenue": None,  # No fabricated revenue figure
            "payrollToRevenueRatio": None,
        },
        "pendingRequests": pending_requests,
        "departmentRows": selected_period_depts,
        "departmentSalaryStructures": department_salary_structures,
        "history": history,
        "trend": trend,
    }


@router.get("/payroll/department-summary/details")
def get_department_payroll_details(
    runId: str = Query(..., min_length=1),
    department: str = Query(..., min_length=1),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    """Drill-down view for one department inside one payroll run.

    Strictly tenant-isolated and role-protected (Manager, HR, Admin only).
    """
    _deny_it_admin_salary(user)
    if _role(user) not in _DEPT_SUMMARY_ALLOWED_ROLES:
        raise AppError(status.HTTP_403_FORBIDDEN, "Access denied.")

    tenant_id = require_verified_tenant_context(db, user)
    run = db.get(PayrollRun, runId.strip())
    if not run or run.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Payroll run not found.")

    st = payroll_status(run.status)
    mgr_rev = _latest_manager_review_map(db, [run.id]).get(run.id)
    approval_status = _manager_display_status(run.status, mgr_rev)
    run_pay_status = "Paid" if st == "Paid" else ("Not Payable" if st == "Rejected" else "Pending Payment")

    target_dept = department.strip().lower()
    items = db.scalars(
        select(PayrollRunItem).where(PayrollRunItem.payroll_run_id == run.id).order_by(PayrollRunItem.employee_id.asc())
    ).all()

    matched = [
        it for it in items
        if ((it.department or "").strip() or "Unassigned").lower() == target_dept
    ]
    emp_ids = [it.employee_id for it in matched]
    emp_map = {
        e.id: e for e in db.scalars(select(Employee).where(Employee.id.in_(emp_ids))).all()
    } if emp_ids else {}

    tot_gross = ZERO
    tot_ded = ZERO
    tot_net = ZERO
    tot_paid = ZERO
    employees_out: list[dict[str, Any]] = []

    for it in matched:
        g = q2(it.gross_salary)
        d = q2(it.total_deductions)
        n = q2(it.net_salary)
        is_paid = (run_pay_status == "Paid") or (payroll_status(it.status) == "Paid")
        tot_gross += g
        tot_ded += d
        tot_net += n
        if is_paid:
            tot_paid += n
        emp_obj = emp_map.get(it.employee_id)
        employees_out.append(
            {
                "employeeId": it.employee_id,
                "employeeName": it.employee_name or (emp_obj.name if emp_obj else it.employee_id),
                "designation": (emp_obj.designation if emp_obj else "") or "",
                "grossSalary": float(g),
                "totalDeductions": float(d),
                "netSalary": float(n),
                "paymentStatus": "Paid" if is_paid else run_pay_status,
            }
        )

    return {
        "success": True,
        "data": {
            "runId": run.id,
            "department": department.strip(),
            "payPeriod": normalize_pay_period(run.pay_period),
            "approvalStatus": approval_status,
            "paymentStatus": "Paid" if tot_paid >= tot_net and tot_net > ZERO else ("Partially Paid" if tot_paid > ZERO else run_pay_status),
            "paymentDate": getattr(run, "paid_at", None) if st == "Paid" else None,
            "totals": {
                "grossPayroll": float(q2(tot_gross)),
                "totalDeductions": float(q2(tot_ded)),
                "netPayroll": float(q2(tot_net)),
                "paidAmount": float(q2(tot_paid)),
                "remainingAmount": float(max(ZERO, q2(tot_net - tot_paid))),
            },
            "employees": employees_out,
        },
    }


@router.post("/payroll/runs/{run_id}/manager-review")
def manager_review_payroll_run(
    run_id: str,
    payload: ManagerPayrollReviewRequest,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    """Manager Approve or Reject an HR-submitted payroll run.

    - Approve: records Manager ID, timestamp, and comment in audit_events and advances
      the run to the Admin final approval stage (keeps run status 'Pending Approval').
    - Reject: requires comment (>= 3 chars), sets run status 'Rejected', and logs audit trail.
    - Strictly isolated to the caller's tenant and MANAGER role only.
    """
    _deny_it_admin_salary(user)
    if _role(user) != "MANAGER":
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "Only a Manager can review and approve/reject Manager payroll approval requests.",
        )

    tenant_id = require_verified_tenant_context(db, user)
    run = db.get(PayrollRun, run_id)
    if not run or run.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Payroll run not found.")

    current_status = payroll_status(run.status)
    if current_status != "Pending Approval":
        raise AppError(
            status.HTTP_409_CONFLICT,
            f"Payroll run '{run.pay_period}' is not awaiting Manager approval (current status: {current_status}).",
        )

    existing_mgr = _latest_manager_review_map(db, [run.id]).get(run.id)
    if existing_mgr and existing_mgr.get("status") == "Approved":
        raise AppError(
            status.HTTP_409_CONFLICT,
            f"Payroll run '{run.pay_period}' has already been approved by a Manager and is awaiting Admin final approval.",
        )

    action = (payload.action or "").strip().lower()
    comment = (payload.comment or "").strip()
    now = now_iso()

    if action == "approve":
        record_payroll_audit(
            db,
            action="PAYROLL_MANAGER_APPROVED",
            actor_id=user.employee_id,
            actor_name=user.email,
            actor_role=user.role,
            target_id=run.id,
            target_name=normalize_pay_period(run.pay_period),
            details={
                "from": "Pending Approval (Manager Review)",
                "to": "Pending Approval (Awaiting Admin Final Approval)",
                "comment": comment,
                "payPeriod": normalize_pay_period(run.pay_period),
            },
        )
        run.updated_by = user.employee_id
        run.updated_at = now
        db.commit()
        return {
            "success": True,
            "data": {
                "runId": run.id,
                "payPeriod": normalize_pay_period(run.pay_period),
                "managerApprovalStatus": "Approved",
                "status": "Pending Approval",
                "nextStage": "Admin Final Approval",
                "reviewedBy": user.employee_id,
                "reviewedAt": now,
                "comment": comment,
            },
        }

    if action == "reject":
        if len(comment) < 3:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "A rejection reason/comment of at least 3 characters is required.",
            )
        run.status = "Rejected"
        run.rejected_by = user.employee_id
        run.rejected_at = now
        run.rejection_reason = comment
        run.updated_by = user.employee_id
        run.updated_at = now
        for item in db.scalars(select(PayrollRunItem).where(PayrollRunItem.payroll_run_id == run.id)).all():
            item.status = "Rejected"
        for slip in db.scalars(select(PayslipRecord).where(PayslipRecord.payroll_run_id == run.id)).all():
            slip.status = "Rejected"
        record_payroll_audit(
            db,
            action="PAYROLL_MANAGER_REJECTED",
            actor_id=user.employee_id,
            actor_name=user.email,
            actor_role=user.role,
            target_id=run.id,
            target_name=normalize_pay_period(run.pay_period),
            details={
                "from": "Pending Approval",
                "to": "Rejected",
                "comment": comment,
                "payPeriod": normalize_pay_period(run.pay_period),
            },
        )
        db.commit()
        return {
            "success": True,
            "data": {
                "runId": run.id,
                "payPeriod": normalize_pay_period(run.pay_period),
                "managerApprovalStatus": "Rejected",
                "status": "Rejected",
                "reviewedBy": user.employee_id,
                "reviewedAt": now,
                "comment": comment,
            },
        }

    raise AppError(status.HTTP_400_BAD_REQUEST, "Invalid action. Expected 'approve' or 'reject'.")


@router.post("/payroll/runs/{run_id}/deposit")
def initiate_payroll_deposit(
    run_id: str,
    user: CurrentUser = Depends(require_hr),
    db: Session = Depends(get_db),
):
    """Idempotent HR Deposit initiation.

    Moves an Admin-approved payroll run from 'Approved' -> 'Processing'.
    Never marks a run as 'Paid' automatically — an external bank payment or explicit
    payment confirmation with verified transaction reference is required.
    """
    _deny_it_admin_salary(user)
    if _role(user) not in _PAYROLL_ADMIN_ROLES:
        raise AppError(status.HTTP_403_FORBIDDEN, "Only HR or Admin can initiate payroll deposit.")

    tenant_id = require_verified_tenant_context(db, user)
    run = db.get(PayrollRun, run_id)
    if not run or run.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Payroll run not found.")

    current_status = payroll_status(run.status)
    if current_status == "Processing":
        raise AppError(
            status.HTTP_409_CONFLICT,
            f"Deposit has already been initiated for payroll run '{run.id}' ({run.pay_period}).",
        )
    if current_status == "Paid":
        raise AppError(
            status.HTTP_409_CONFLICT,
            f"Payroll run '{run.id}' ({run.pay_period}) is already marked Paid.",
        )
    if current_status not in {"Approved", "Locked"}:
        raise AppError(
            status.HTTP_409_CONFLICT,
            f"Only Admin-approved payroll runs are eligible for deposit (current status: {current_status}).",
        )

    now = now_iso()
    run.status = "Processing"
    run.updated_by = user.employee_id
    run.updated_at = now
    record_payroll_audit(
        db,
        action="PAYROLL_DEPOSIT_INITIATED",
        actor_id=user.employee_id,
        actor_name=user.email,
        actor_role=user.role,
        target_id=run.id,
        target_name=normalize_pay_period(run.pay_period),
        details={
            "from": current_status,
            "to": "Processing",
            "paymentGateway": "not_configured",
            "note": "Deposit initiated; awaiting verified bank payment confirmation before marking Paid.",
        },
    )
    db.commit()
    return {
        "success": True,
        "data": {
            **_serialize_run(run),
            "paymentStatus": "Processing",
            "paymentGatewayConfigured": False,
            "message": "Deposit initiated (status: Processing). External bank payment gateway is not configured; confirm payment with a verified transaction reference to mark Paid.",
        },
    }


class ConfirmPaymentRequest(BaseModel):
    paymentReference: str = Field(..., min_length=3, max_length=120)
    paymentMethod: str = Field(default="Bank Transfer", max_length=60)


@router.post("/payroll/runs/{run_id}/confirm-payment")
def confirm_payroll_payment(
    run_id: str,
    payload: ConfirmPaymentRequest,
    user: CurrentUser = Depends(require_hr),
    db: Session = Depends(get_db),
):
    """Confirm verified bank payment and transition payroll run from 'Processing' -> 'Paid'."""
    _deny_it_admin_salary(user)
    if _role(user) not in _PAYROLL_ADMIN_ROLES:
        raise AppError(status.HTTP_403_FORBIDDEN, "Only HR or Admin can confirm payroll payment.")

    tenant_id = require_verified_tenant_context(db, user)
    run = db.get(PayrollRun, run_id)
    if not run or run.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Payroll run not found.")

    current_status = payroll_status(run.status)
    if current_status == "Paid":
        raise AppError(status.HTTP_409_CONFLICT, f"Payroll run '{run.id}' is already marked Paid.")
    if current_status != "Processing":
        raise AppError(
            status.HTTP_409_CONFLICT,
            f"Payroll run must be in 'Processing' (deposit initiated) before confirming payment (current status: {current_status}).",
        )

    ref = payload.paymentReference.strip()
    if len(ref) < 3:
        raise AppError(status.HTTP_400_BAD_REQUEST, "A valid payment transaction reference is required.")

    now = now_iso()
    run.status = "Paid"
    run.paid_by = user.employee_id
    run.paid_at = now
    run.updated_by = user.employee_id
    run.updated_at = now
    for it in db.scalars(select(PayrollRunItem).where(PayrollRunItem.payroll_run_id == run.id)).all():
        it.status = "Paid"
    for sl in db.scalars(select(PayslipRecord).where(PayslipRecord.payroll_run_id == run.id)).all():
        sl.status = "Paid"
    # Mark included approved reimbursements and payroll-timed bonus batches as Paid.
    run_emp_ids = [
        it.employee_id
        for it in db.scalars(select(PayrollRunItem).where(PayrollRunItem.payroll_run_id == run.id)).all()
    ]
    if run_emp_ids:
        for claim in db.scalars(
            select(Reimbursement).where(
                Reimbursement.tenant_id == run.tenant_id,
                Reimbursement.employee_id.in_(run_emp_ids),
                Reimbursement.status == "Approved",
                Reimbursement.include_in_payroll.is_(True),
                or_(
                    Reimbursement.pay_period == run.pay_period,
                    Reimbursement.pay_period.is_(None),
                ),
            )
        ).all():
            claim.status = "Paid"
            claim.payroll_run_id = run.id
            claim.updated_by = user.employee_id
            claim.updated_at = now
    norm_period = normalize_pay_period(run.pay_period).lower()
    raw_period = (run.pay_period or "").strip().lower()
    for bonus in db.scalars(
        select(BonusBatch).where(
            BonusBatch.tenant_id == run.tenant_id,
            BonusBatch.status == "Approved",
            BonusBatch.payment_timing == "payroll",
            func.lower(func.trim(BonusBatch.pay_cycle)).in_({norm_period, raw_period}),
        )
    ).all():
        bonus.status = "Paid"
        bonus.payroll_run_id = run.id
        bonus.updated_at = now
    record_payroll_audit(
        db,
        action="PAYROLL_PAYMENT_CONFIRMED",
        actor_id=user.employee_id,
        actor_name=user.email,
        actor_role=user.role,
        target_id=run.id,
        target_name=normalize_pay_period(run.pay_period),
        details={
            "from": "Processing",
            "to": "Paid",
            "paymentReference": ref,
            "paymentMethod": payload.paymentMethod.strip() or "Bank Transfer",
        },
    )
    db.commit()
    return {
        "success": True,
        "data": {
            **_serialize_run(run),
            "paymentStatus": "Paid",
            "paymentReference": ref,
            "paymentMethod": payload.paymentMethod.strip() or "Bank Transfer",
        },
    }


@router.get("/payroll/manager/team-salary-structures")
def get_manager_team_salary_structures(
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    """Strictly Manager-scoped team salary structures.

    Uses the JWT-authenticated Manager's actual reporting hierarchy (departments they head
    plus direct reports from employee profile metadata). NEVER falls back to company-wide
    employees or salary structures.
    """
    _deny_it_admin_salary(user)
    if _role(user) != "MANAGER":
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "Access denied. This endpoint is restricted to authenticated Manager accounts.",
        )

    tenant_id = require_verified_tenant_context(db, user)
    team_ids = set(get_task_team_employee_ids(db, user) or [])
    # Exclude self so table reflects employees reporting to this Manager
    team_ids.discard(user.employee_id)

    if not team_ids:
        return {
            "success": True,
            "count": 0,
            "teamEmployeeCount": 0,
            "hierarchyMissing": True,
            "message": "No employees are currently assigned to report to this Manager.",
            "data": [],
        }

    team_emps = {
        e.id: e
        for e in db.scalars(
            select(Employee).where(
                Employee.id.in_(team_ids),
                Employee.organization_id == user.organization_id,
                Employee.is_active == 1,
            )
        ).all()
    }
    if not team_emps:
        return {
            "success": True,
            "count": 0,
            "teamEmployeeCount": 0,
            "hierarchyMissing": False,
            "message": "No active reporting employees found for this Manager.",
            "data": [],
        }

    structs = db.scalars(
        select(SalaryStructure)
        .where(
            SalaryStructure.tenant_id == tenant_id,
            SalaryStructure.employee_id.in_(list(team_emps.keys())),
            SalaryStructure.status == "Active",
        )
        .order_by(SalaryStructure.effective_from.desc(), SalaryStructure.created_at.desc())
    ).all()

    # Keep latest Active structure per employee
    by_emp: dict[str, SalaryStructure] = {}
    for s in structs:
        by_emp.setdefault(s.employee_id, s)

    rows = []
    for emp_id, emp in sorted(team_emps.items(), key=lambda kv: (kv[1].name or kv[0]).lower()):
        s = by_emp.get(emp_id)
        if not s:
            continue
        ded = q2(s.employee_pf) + q2(s.professional_tax) + q2(s.tds) + q2(s.other_deductions)
        rows.append(
            {
                "employeeId": emp.id,
                "employeeName": emp.name or emp.id,
                "department": s.department or emp.department or "",
                "designation": emp.designation or "",
                "monthlyBasic": _d(s.basic_salary),
                "monthlyGross": _d(s.gross_salary),
                "deductions": float(q2(ded)),
                "monthlyNet": _d(s.net_salary),
                "status": s.status,
            }
        )

    response: dict[str, Any] = {
        "success": True,
        "count": len(rows),
        "teamEmployeeCount": len(team_emps),
        "hierarchyMissing": False,
        "data": rows,
    }
    if not rows:
        depts = sorted({(e.department or "").strip() for e in team_emps.values() if (e.department or "").strip()})
        dept_label = ", ".join(depts) if depts else "your team"
        response["message"] = (
            f"{len(team_emps)} reporting employee{'s' if len(team_emps) != 1 else ''} found in "
            f"{dept_label}, but none have an active salary structure in HR Payroll."
        )
    return response


@router.post("/payroll/runs", status_code=status.HTTP_201_CREATED)
def create_payroll_run(
    payload: PayrollRunCreate,
    user: CurrentUser = Depends(require_permission("Payroll", "Process Payroll")),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    period = normalize_pay_period(payload.payPeriod)
    existing = db.scalars(
        select(PayrollRun).where(
            PayrollRun.tenant_id == tenant_id,
            func.lower(func.trim(PayrollRun.pay_period)).in_(pay_period_variants(period)),
        )
    ).first()
    if existing:
        raise AppError(status.HTTP_409_CONFLICT, f"A pay run for {period} already exists ({payroll_status(existing.status)}).")
    # A new pay run always starts at the beginning. Only the approval steps can move it on.
    first_status = payroll_status(payload.status)
    if first_status not in {"Draft", "Calculated"}:
        first_status = "Draft"
    run = PayrollRun(
        id=f"PAY_{secrets.token_hex(4)}",
        tenant_id=tenant_id,
        pay_period=period,
        status=first_status,
        employee_count=payload.employeeCount,
        total_gross=payload.totalGross,
        total_deductions=payload.totalDeductions,
        total_net=payload.totalNet,
        created_by=user.employee_id,
        updated_by=user.employee_id,
        updated_at=now_iso(),
    )
    db.add(run)
    db.commit()
    return {"success": True, "id": run.id, "data": _serialize_run(run)}


@router.post("/payroll/runs/calculate", status_code=status.HTTP_201_CREATED)
def calculate_payroll_run(
    payload: PayrollCalculateRequest,
    user: CurrentUser = Depends(require_payroll_admin),
    db: Session = Depends(get_db),
):
    """Authoritative server-side payroll calculation using Decimal precision.
    Never trusts client-supplied totals.
    """
    tenant_id = require_verified_tenant_context(db, user)
    pay_period = normalize_pay_period(payload.payPeriod)
    if len(pay_period) < 3:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Valid payPeriod is required.")

    existing_run = db.scalars(
        select(PayrollRun).where(
            PayrollRun.tenant_id == tenant_id,
            func.lower(func.trim(PayrollRun.pay_period)).in_(pay_period_variants(pay_period)),
        )
    ).first()
    if existing_run:
        if payroll_status(existing_run.status) in {"Locked", "Paid", "Approved", "Pending Approval"}:
            raise AppError(
                status.HTTP_409_CONFLICT,
                f"Payroll run for '{pay_period}' is already {existing_run.status} and cannot be recalculated.",
            )
        if not payload.allowRecalculate:
            raise AppError(status.HTTP_409_CONFLICT, f"Duplicate payroll run already exists for '{pay_period}'.")

    # Resolve tenant employees (strict tenant isolation + exclude platform SUPER_ADMIN accounts)
    base_emp_stmt = (
        select(Employee)
        .join(Organization, Employee.organization_id == Organization.id)
        .where(
            Organization.tenant_id == tenant_id,
            Employee.is_active == 1,
            func.upper(func.trim(Employee.role)) != "SUPER_ADMIN",
        )
    )
    requested_ids = [e.strip() for e in (payload.employeeIds or []) if e and e.strip()]
    if requested_ids:
        emp_stmt = base_emp_stmt.where(Employee.id.in_(requested_ids))
        employees = list(db.scalars(emp_stmt.order_by(Employee.id.asc())).all())
        if not employees:
            tenant_has_active = db.scalars(base_emp_stmt.limit(1)).first() is not None
            if tenant_has_active:
                raise AppError(
                    status.HTTP_400_BAD_REQUEST,
                    "None of the specified employeeIds match active employees in your tenant. Omit employeeIds (or pass null) to calculate payroll for all active employees in your tenant.",
                )
            raise AppError(status.HTTP_400_BAD_REQUEST, "No active employees found in your tenant for payroll calculation.")
    else:
        employees = list(db.scalars(base_emp_stmt.order_by(Employee.id.asc())).all())
        if not employees:
            raise AppError(status.HTTP_400_BAD_REQUEST, "No active employees found in your tenant for payroll calculation.")

    emp_ids = [e.id for e in employees]

    # Active salary structures applicable to the selected payroll period
    period_bounds = _period_date_bounds(pay_period)
    structures = db.scalars(
        select(SalaryStructure)
        .where(
            SalaryStructure.tenant_id == tenant_id,
            SalaryStructure.employee_id.in_(emp_ids),
            SalaryStructure.status == "Active",
        )
        .order_by(SalaryStructure.effective_from.desc(), SalaryStructure.created_at.desc())
    ).all()
    struct_by_emp: dict[str, SalaryStructure] = {}
    for s in structures:
        if s.employee_id in struct_by_emp:
            continue
        if period_bounds is not None:
            p_start, p_end = period_bounds
            eff_from = (s.effective_from or "").strip()
            eff_to = (s.effective_to or "").strip()
            if eff_from and eff_from > p_end:
                continue
            if eff_to and eff_to < p_start:
                continue
        struct_by_emp[s.employee_id] = s

    # Resolve attendance cutoff window for this period
    cutoff = resolve_payroll_cutoff(pay_period, payload.policyOverrides)
    cutoff_start = cutoff["cutoff_start"]
    cutoff_end = cutoff["cutoff_end"]

    # Fetch attendance records, approved leave requests & holidays inside cutoff window
    att_stmt = select(AttendanceRecord).where(AttendanceRecord.employee_id.in_(emp_ids))
    if cutoff_start and cutoff_end:
        att_stmt = att_stmt.where(
            AttendanceRecord.work_date >= cutoff_start,
            AttendanceRecord.work_date <= cutoff_end,
        )
    att_by_emp: dict[str, list[AttendanceRecord]] = {}
    for rec in db.scalars(att_stmt).all():
        att_by_emp.setdefault(rec.employee_id, []).append(rec)

    lv_stmt = select(LeaveRequest).where(
        LeaveRequest.employee_id.in_(emp_ids),
        LeaveRequest.status == "Approved",
    )
    if cutoff_start and cutoff_end:
        lv_stmt = lv_stmt.where(
            LeaveRequest.start_date <= cutoff_end,
            LeaveRequest.end_date >= cutoff_start,
        )
    lv_by_emp: dict[str, list[LeaveRequest]] = {}
    for lv in db.scalars(lv_stmt).all():
        lv_by_emp.setdefault(lv.employee_id, []).append(lv)

    hol_stmt = select(Holiday).where(Holiday.tenant_id == tenant_id)
    if cutoff_start and cutoff_end:
        hol_stmt = hol_stmt.where(
            Holiday.holiday_date >= cutoff_start,
            Holiday.holiday_date <= cutoff_end,
        )
    holiday_dates = {str(h.holiday_date or "").strip()[:10] for h in db.scalars(hol_stmt).all() if h.holiday_date}

    # Approved LOP for this period
    lops = db.scalars(
        select(LopRecord).where(
            LopRecord.employee_id.in_(emp_ids),
            func.lower(func.trim(LopRecord.payroll_month)) == pay_period.lower(),
            LopRecord.status == "Approved",
        )
    ).all()
    lop_days_by_emp: dict[str, Decimal] = {}
    for l in lops:
        lop_days_by_emp[l.employee_id] = lop_days_by_emp.get(l.employee_id, ZERO) + q2(l.days)

    # Approved bonuses included in payroll for this cycle
    approved_batches = db.scalars(
        select(BonusBatch).where(
            BonusBatch.tenant_id == tenant_id,
            func.lower(func.trim(BonusBatch.pay_cycle)) == pay_period.lower(),
            BonusBatch.status == "Approved",
            BonusBatch.payment_timing == "payroll",
        )
    ).all()
    batch_ids = [b.id for b in approved_batches]
    bonus_by_emp: dict[str, Decimal] = {}
    if batch_ids:
        for bi in db.scalars(select(BonusItem).where(BonusItem.batch_id.in_(batch_ids))).all():
            bonus_by_emp[bi.employee_id] = bonus_by_emp.get(bi.employee_id, ZERO) + q2(bi.amount)

    # Active employee benefit assignments (Earning category added to gross)
    benefit_rows = db.scalars(
        select(EmployeeBenefitAssignment).where(
            EmployeeBenefitAssignment.tenant_id == tenant_id,
            EmployeeBenefitAssignment.employee_id.in_(emp_ids),
            EmployeeBenefitAssignment.status == "Active",
        )
    ).all()
    benefit_by_emp: dict[str, Decimal] = {}
    for ba in benefit_rows:
        if (ba.category or "").strip().lower() == "earning":
            benefit_by_emp[ba.employee_id] = benefit_by_emp.get(ba.employee_id, ZERO) + q2(ba.amount)

    # Approved reimbursements included in payroll for this period
    reimbs = db.scalars(
        select(Reimbursement).where(
            Reimbursement.tenant_id == tenant_id,
            Reimbursement.employee_id.in_(emp_ids),
            Reimbursement.status == "Approved",
            Reimbursement.include_in_payroll.is_(True),
        )
    ).all()
    reimb_by_emp: dict[str, Decimal] = {}
    for rm in reimbs:
        if not rm.pay_period or rm.pay_period.strip().lower() == pay_period.lower():
            reimb_by_emp[rm.employee_id] = reimb_by_emp.get(rm.employee_id, ZERO) + q2(rm.amount)

    now = now_iso()
    if existing_run:
        run = existing_run
        # Clear previous draft/calculated items & payslips for clean recalculation
        for old_item in db.scalars(select(PayrollRunItem).where(PayrollRunItem.payroll_run_id == run.id)).all():
            db.delete(old_item)
        for old_slip in db.scalars(select(PayslipRecord).where(PayslipRecord.payroll_run_id == run.id)).all():
            db.delete(old_slip)
        db.flush()
    else:
        run = PayrollRun(
            id=f"PAY_{secrets.token_hex(4)}",
            tenant_id=tenant_id,
            pay_period=pay_period,
            status="Calculated",
            created_by=user.employee_id,
            created_at=now,
        )
        db.add(run)
        db.flush()

    total_gross = ZERO
    total_deductions = ZERO
    total_net = ZERO
    total_employer = ZERO
    created_items: list[PayrollRunItem] = []
    warnings_summary: list[dict[str, Any]] = []

    for emp in employees:
        sal = struct_by_emp.get(emp.id)
        item_warnings: list[str] = []
        if not sal:
            item_warnings.append("MISSING_SALARY_STRUCTURE")
            warnings_summary.append({"employeeId": emp.id, "employeeName": emp.name, "warning": "Missing active salary structure."})
            continue

        profile = {}
        try:
            profile = json.loads(emp.profile_json or "{}") if getattr(emp, "profile_json", None) else {}
        except Exception:
            profile = {}
        join_date = (
            getattr(emp, "joining_date", None)
            or profile.get("joiningDate")
            or profile.get("dateOfJoining")
            or profile.get("joinDate")
        )
        exit_date = (
            getattr(emp, "last_working_date", None)
            or profile.get("relievingDate")
            or profile.get("exitDate")
            or profile.get("lastWorkingDay")
            or profile.get("resignationDate")
        )

        att_summary = compute_attendance_summary(
            cutoff_start=cutoff_start,
            cutoff_end=cutoff_end,
            attendance_records=att_by_emp.get(emp.id, []),
            approved_leaves=lv_by_emp.get(emp.id, []),
            holiday_dates=holiday_dates,
            explicit_lop_days=lop_days_by_emp.get(emp.id, ZERO),
            joining_date=join_date,
            exit_date=exit_date,
            default_period_days=cutoff["period_days"],
        )
        att_summary["cutoffLabel"] = cutoff["cutoff_label"]
        for w in att_summary.get("warnings", []):
            item_warnings.append(w)
            if w == "NO_ATTENDANCE_RECORDS":
                warnings_summary.append({
                    "employeeId": emp.id,
                    "employeeName": emp.name,
                    "warning": f"No attendance records found for cutoff period {cutoff['cutoff_label']}.",
                })

        calc = compute_employee_payroll_item(
            basic_salary=q2(sal.basic_salary),
            hra=q2(sal.hra),
            da=q2(sal.da),
            conveyance_allowance=q2(sal.conveyance_allowance),
            medical_allowance=q2(sal.medical_allowance),
            other_allowances=q2(sal.other_allowances),
            special_allowance=q2(sal.special_allowance),
            employer_pf=q2(sal.employer_pf),
            gratuity=q2(sal.gratuity),
            insurance=q2(sal.insurance),
            other_deductions=q2(sal.other_deductions),
            pf_applicable=bool(sal.pf_applicable),
            pt_applicable=bool(sal.pt_applicable),
            pf_on_actual=bool(sal.pf_on_actual),
            lop_days=q2(att_summary["effectiveLopDays"]),
            bonus_amount=bonus_by_emp.get(emp.id, ZERO),
            benefit_amount=benefit_by_emp.get(emp.id, ZERO),
            reimbursement_amount=reimb_by_emp.get(emp.id, ZERO),
            policy_overrides=payload.policyOverrides,
        )

        breakdown = {
            "earnings": {
                "Basic Salary": _d(sal.basic_salary),
                "HRA": _d(sal.hra),
                "DA": _d(sal.da),
                "Conveyance Allowance": _d(sal.conveyance_allowance),
                "Medical Allowance": _d(sal.medical_allowance),
                "Special Allowance": _d(sal.special_allowance),
                "Other Allowances": _d(sal.other_allowances),
                "Bonus": _d(calc["bonus_amount"]),
                "Benefits": _d(calc["benefit_amount"]),
                "Reimbursements": _d(calc["reimbursement_amount"]),
            },
            "deductions": {
                "LOP Deduction": _d(calc["lop_deduction"]),
                "Employee PF": _d(calc["employee_pf"]),
                "Professional Tax": _d(calc["professional_tax"]),
                "TDS": _d(calc["tds"]),
                "Other Deductions": _d(calc["other_deductions"]),
            },
            "employerContributions": {
                "Employer PF": _d(calc["employer_pf"]),
                "Gratuity": _d(calc["gratuity"]),
                "Insurance": _d(calc["insurance"]),
            },
            "attendance": att_summary,
            "lopDays": _d(calc["lop_days"]),
            "department": emp.department or "",
            "designation": emp.designation or "",
        }

        item = PayrollRunItem(
            id=f"PRI_{secrets.token_hex(4)}",
            payroll_run_id=run.id,
            tenant_id=tenant_id,
            employee_id=emp.id,
            employee_name=emp.name,
            department=emp.department,
            salary_structure_id=sal.id,
            basic_salary=q2(sal.basic_salary),
            hra=q2(sal.hra),
            da=q2(sal.da),
            special_allowance=q2(sal.special_allowance),
            conveyance_allowance=q2(sal.conveyance_allowance),
            medical_allowance=q2(sal.medical_allowance),
            other_allowances=q2(sal.other_allowances),
            gross_salary=calc["gross_salary"],
            lop_days=calc["lop_days"],
            lop_deduction=calc["lop_deduction"],
            bonus_amount=calc["bonus_amount"],
            benefit_amount=calc["benefit_amount"],
            reimbursement_amount=calc["reimbursement_amount"],
            employee_pf=calc["employee_pf"],
            employer_pf=calc["employer_pf"],
            gratuity=calc["gratuity"],
            insurance=calc["insurance"],
            professional_tax=calc["professional_tax"],
            tds=calc["tds"],
            other_deductions=calc["other_deductions"],
            total_deductions=calc["total_deductions"],
            employer_contributions=calc["employer_contributions"],
            net_salary=calc["net_salary"],
            breakdown_json=json.dumps(breakdown),
            warnings_json=json.dumps(item_warnings),
            status="Calculated",
            created_at=now,
        )
        db.add(item)
        created_items.append(item)

        if payload.generatePayslips:
            db.add(
                PayslipRecord(
                    id=f"SLP_{secrets.token_hex(4)}",
                    payroll_run_id=run.id,
                    tenant_id=tenant_id,
                    salary_structure_id=sal.id,
                    employee_id=emp.id,
                    employee_name=emp.name,
                    pay_period=pay_period,
                    gross_salary=float(calc["gross_salary"]),
                    total_deductions=float(calc["total_deductions"]),
                    net_salary=float(calc["net_salary"]),
                    status="Calculated",
                    breakdown_json=json.dumps(breakdown),
                    created_at=now,
                )
            )

        total_gross += calc["gross_salary"]
        total_deductions += calc["total_deductions"]
        total_net += calc["net_salary"]
        total_employer += calc["employer_contributions"]

    run.employee_count = len(created_items)
    run.total_gross = float(q2(total_gross))
    run.total_deductions = float(q2(total_deductions))
    run.total_net = float(q2(total_net))
    run.total_employer_contributions = q2(total_employer)
    run.status = "Calculated"
    run.policy_json = json.dumps(payload.policyOverrides or {})
    run.updated_by = user.employee_id
    run.updated_at = now

    record_payroll_audit(
        db,
        action="PAYROLL_CALCULATED",
        actor_id=user.employee_id,
        actor_name=user.email,
        actor_role=user.role,
        target_id=run.id,
        target_name=pay_period,
        details={
            "employeeCount": run.employee_count,
            "totalGross": run.total_gross,
            "totalNet": run.total_net,
            "missingStructures": len(warnings_summary),
        },
    )
    db.commit()
    return {
        "success": True,
        "id": run.id,
        "data": _serialize_run(run, created_items),
        "warnings": warnings_summary,
    }


@router.patch("/payroll/runs/{run_id}/status")
def update_payroll_run_status(
    run_id: str,
    payload: PayrollRunStatusUpdate,
    user: CurrentUser = Depends(require_payroll_admin),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    run = db.get(PayrollRun, run_id)
    if not run or run.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Payroll run not found.")

    current_status = payroll_status(run.status)
    target = payroll_status(payload.status)
    allowed = PAYROLL_ALLOWED_TRANSITIONS.get(current_status, set())
    if target not in allowed:
        raise AppError(
            status.HTTP_409_CONFLICT,
            f"Invalid payroll status transition from '{current_status}' to '{target}'.",
        )

    role = _role(user)
    now = now_iso()
    comment = (payload.comment or "").strip()

    # Unlocking Locked -> Approved is strictly restricted to ADMIN / SUPER_ADMIN with mandatory reason
    if current_status == "Locked" and target == "Approved":
        if role not in {"ADMIN", "SUPER_ADMIN"}:
            raise AppError(status.HTTP_403_FORBIDDEN, "Only Admin or Super Admin can unlock a locked payroll run.")
        if len(comment) < 5:
            raise AppError(status.HTTP_400_BAD_REQUEST, "Unlock reason must be at least 5 characters.")
        run.unlocked_by = user.employee_id
        run.unlocked_at = now
        run.unlock_reason = comment
    elif target == "Pending Approval":
        try:
            run_policy = json.loads(getattr(run, "policy_json", None) or "{}")
        except Exception:
            run_policy = {}
        require_att = run_policy.get("requireAttendanceForConfirmation", True)
        if require_att:
            missing_names = []
            for it in db.scalars(select(PayrollRunItem).where(PayrollRunItem.payroll_run_id == run.id)).all():
                try:
                    it_warns = json.loads(it.warnings_json or "[]")
                except Exception:
                    it_warns = []
                if "NO_ATTENDANCE_RECORDS" in it_warns:
                    missing_names.append(it.employee_name or it.employee_id)
            if missing_names:
                preview = ", ".join(missing_names[:5])
                suffix = f" (+{len(missing_names) - 5} more)" if len(missing_names) > 5 else ""
                raise AppError(
                    status.HTTP_400_BAD_REQUEST,
                    f"Cannot confirm salary & submit for approval: attendance records are missing for {len(missing_names)} employee(s): {preview}{suffix}. Record attendance for the cutoff period and recalculate payroll.",
                )
        run.submitted_by = user.employee_id
        run.submitted_at = now
    elif target == "Approved":
        # Maker-checker: the person who submitted the run cannot approve it (Admin/Super Admin may,
        # unless PAYROLL_SEPARATE_APPROVER=strict). Set PAYROLL_SEPARATE_APPROVER=off for one-person HR teams.
        mode = (os.getenv("PAYROLL_SEPARATE_APPROVER") or "on").strip().lower()
        if (
            mode != "off"
            and run.submitted_by
            and run.submitted_by == user.employee_id
            and (mode == "strict" or role not in {"ADMIN", "SUPER_ADMIN"})
        ):
            raise AppError(
                status.HTTP_403_FORBIDDEN,
                "You submitted this pay run, so another approver (or an Admin) must approve it.",
            )
        run.approved_by = user.employee_id
        run.approved_at = now
        run.approval_comment = comment or None
    elif target == "Rejected":
        if len(comment) < 3:
            raise AppError(status.HTTP_400_BAD_REQUEST, "Rejection reason is required.")
        run.rejected_by = user.employee_id
        run.rejected_at = now
        run.rejection_reason = comment
    elif target == "Locked":
        run.locked_by = user.employee_id
        run.locked_at = now
    elif target == "Paid":
        pay_ref = (payload.paymentReference or "").strip()
        if len(pay_ref) < 3:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "A valid payment transaction reference (paymentReference) is required to mark payroll as Paid.",
            )
        # As in Zoho Payroll: record payments in order. An earlier approved/locked month must be paid first.
        this_start = (_period_date_bounds(run.pay_period) or ("", ""))[0]
        if this_start:
            for other in db.scalars(select(PayrollRun).where(PayrollRun.tenant_id == run.tenant_id,
                                                             PayrollRun.id != run.id,
                                                             PayrollRun.status.in_(["Approved", "Locked"]))).all():
                other_start = (_period_date_bounds(other.pay_period) or ("", ""))[0]
                if other_start and other_start < this_start:
                    raise AppError(
                        status.HTTP_409_CONFLICT,
                        f"Record the payment for {other.pay_period} first. Pay runs are paid in order.",
                    )
        # BUG-015: Mark approved reimbursements included in this run as Paid so they are never paid twice.
        run_emp_ids = [
            it.employee_id
            for it in db.scalars(select(PayrollRunItem).where(PayrollRunItem.payroll_run_id == run.id)).all()
        ]
        if run_emp_ids:
            claims_to_pay = db.scalars(
                select(Reimbursement).where(
                    Reimbursement.tenant_id == run.tenant_id,
                    Reimbursement.employee_id.in_(run_emp_ids),
                    Reimbursement.status == "Approved",
                    Reimbursement.include_in_payroll.is_(True),
                    or_(
                        Reimbursement.pay_period == run.pay_period,
                        Reimbursement.pay_period.is_(None),
                    ),
                )
            ).all()
            for claim in claims_to_pay:
                claim.status = "Paid"
                claim.pay_period = run.pay_period
                claim.updated_by = user.employee_id
                claim.updated_at = now
        run.paid_by = user.employee_id
        run.paid_at = now
        # Propagate Paid status to payslips & linked approved items
        for slip in db.scalars(select(PayslipRecord).where(PayslipRecord.payroll_run_id == run.id)).all():
            slip.status = "Paid"
    if target in {"Approved", "Locked", "Rejected"}:
        # Keep each payslip's status in step with its pay run (Paid is set above).
        for slip in db.scalars(select(PayslipRecord).where(PayslipRecord.payroll_run_id == run.id)).all():
            slip.status = target
    run.status = target
    run.updated_by = user.employee_id
    run.updated_at = now

    for item in db.scalars(select(PayrollRunItem).where(PayrollRunItem.payroll_run_id == run.id)).all():
        item.status = target

    record_payroll_audit(
        db,
        action=f"PAYROLL_STATUS_{target.upper().replace(' ', '_')}",
        actor_id=user.employee_id,
        actor_name=user.email,
        actor_role=user.role,
        target_id=run.id,
        target_name=run.pay_period,
        details={"from": current_status, "to": target, "comment": comment},
    )
    db.commit()
    return {"success": True, "data": _serialize_run(run)}


# ============================================================
# 3. PAYSLIPS & SERVER-SIDE PDF GENERATION
# ============================================================


@router.get("/payroll/payslips")
def list_payslips(
    employeeId: str | None = Query(default=None),
    mine: bool = Query(default=False),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    # IT Administration has no access to other people's salary data, but like every employee
    # they can see their own payslips (the scope below is only their own employee id).
    accessible_ids = _payroll_employee_ids(db, user)
    own_only = mine or _role(user) not in _PAYROLL_ADMIN_ROLES
    if own_only:
        # Managers and team leads also see only their own payslips.
        accessible_ids = {user.employee_id}
    stmt = select(PayslipRecord).where(PayslipRecord.employee_id.in_(accessible_ids))
    if own_only:
        # Like Zoho Payroll, people see a payslip only once its pay run is approved.
        stmt = stmt.join(PayrollRun, PayrollRun.id == PayslipRecord.payroll_run_id).where(
            PayrollRun.status.in_(RELEASED_RUN_STATUSES)
        )
    if employeeId:
        target_id = _require_payroll_employee(db, user, employeeId)
        stmt = stmt.where(PayslipRecord.employee_id == target_id)
    rows = db.scalars(stmt.order_by(PayslipRecord.created_at.desc())).all()
    items = [_serialize_payslip(p) for p in rows]
    return {"count": len(items), "data": items}


@router.post("/payroll/payslips", status_code=status.HTTP_201_CREATED)
def create_payslip(
    payload: PayslipCreate,
    user: CurrentUser = Depends(require_permission("Payroll", "Generate Payslips")),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    employee_id = _require_payroll_employee(db, user, payload.employeeId)
    if payload.payrollRunId:
        linked_run = db.get(PayrollRun, payload.payrollRunId)
        if not linked_run or linked_run.tenant_id != tenant_id:
            raise AppError(status.HTTP_404_NOT_FOUND, "Payroll run not found.")
    slip = PayslipRecord(
        id=f"SLP_{secrets.token_hex(4)}",
        payroll_run_id=payload.payrollRunId,
        tenant_id=tenant_id,
        employee_id=employee_id,
        employee_name=payload.employeeName,
        pay_period=normalize_pay_period(payload.payPeriod),
        gross_salary=payload.grossSalary,
        total_deductions=payload.totalDeductions,
        net_salary=payload.netSalary,
        status=payload.status.strip(),
        breakdown_json=json.dumps(payload.breakdown or {}),
    )
    db.add(slip)
    db.commit()
    return {"success": True, "id": slip.id, "data": _serialize_payslip(slip)}


@router.get("/payroll/payslips/{payslip_id}/pdf")
def download_payslip_pdf(
    payslip_id: str,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    # Own payslip only for IT Administration (checked below: not a payroll admin role).
    tenant_id = require_verified_tenant_context(db, user)
    slip = db.get(PayslipRecord, payslip_id)
    if not slip:
        raise AppError(status.HTTP_404_NOT_FOUND, "Payslip not found.")
    if slip.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Payslip not found.")

    role = _role(user)
    if role not in _PAYROLL_ADMIN_ROLES and slip.employee_id != user.employee_id:
        raise AppError(status.HTTP_403_FORBIDDEN, "You can only download your own payslips.")
    if role not in _PAYROLL_ADMIN_ROLES:
        run = db.get(PayrollRun, slip.payroll_run_id) if slip.payroll_run_id else None
        if run is None or run.status not in RELEASED_RUN_STATUSES:
            raise AppError(status.HTTP_404_NOT_FOUND, "Payslip not found.")

    emp = db.get(Employee, slip.employee_id)
    org = db.get(Organization, emp.organization_id) if emp and emp.organization_id else None
    breakdown = json.loads(slip.breakdown_json or "{}")

    raw_earnings = breakdown.get("earnings") or {}
    raw_deductions = breakdown.get("deductions") or {}
    raw_employer = breakdown.get("employerContributions") or {}

    earnings = [(k, v) for k, v in raw_earnings.items() if v not in (None, 0, 0.0)] or [("Gross Salary", slip.gross_salary)]
    deductions = [(k, v) for k, v in raw_deductions.items() if v not in (None, 0, 0.0)] or [("Total Deductions", slip.total_deductions)]
    employer_contribs = [(k, v) for k, v in raw_employer.items() if v not in (None, 0, 0.0)]

    pdf_bytes = generate_payslip_pdf(
        company_name=org.name if org else "Technomold IT Solutions Pvt Ltd",
        company_address=org.tagline if org else "Official Salary Statement",
        payslip_id=slip.id,
        employee_id=slip.employee_id,
        employee_name=slip.employee_name or (emp.name if emp else slip.employee_id),
        department=breakdown.get("department") or (emp.department if emp else ""),
        designation=breakdown.get("designation") or (emp.designation if emp else ""),
        pay_period=slip.pay_period,
        status=slip.status,
        gross_salary=slip.gross_salary,
        total_deductions=slip.total_deductions,
        net_salary=slip.net_salary,
        earnings=earnings,
        deductions=deductions,
        employer_contributions=employer_contribs or None,
    )
    safe_period = slip.pay_period.replace(" ", "_").replace("/", "-")
    filename = f"Payslip_{slip.employee_id}_{safe_period}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ============================================================
# 4. LOP MANAGEMENT (with server-side daily rate calculation)
# ============================================================


@router.get("/payroll/lop")
def list_lop_records(
    payrollMonth: str | None = Query(default=None),
    department: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _deny_it_admin_salary(user)
    accessible_ids = _payroll_employee_ids(db, user)
    if not accessible_ids:
        return {"count": 0, "data": []}
    stmt = select(LopRecord).where(LopRecord.employee_id.in_(accessible_ids))
    if payrollMonth and payrollMonth.strip() and payrollMonth.strip().lower() != "all":
        stmt = stmt.where(func.lower(func.trim(LopRecord.payroll_month)).in_(pay_period_variants(payrollMonth)))
    if department and department.strip() and department.strip().lower() != "all":
        stmt = stmt.where(func.lower(func.trim(LopRecord.department)) == department.strip().lower())
    if status_filter and status_filter.strip() and status_filter.strip().lower() != "all":
        norm_status = status_filter.strip().lower()
        if norm_status == "pending approval":
            stmt = stmt.where(func.lower(func.trim(LopRecord.status)).in_(["pending", "pending approval"]))
        else:
            stmt = stmt.where(func.lower(func.trim(LopRecord.status)) == norm_status)
    rows = db.scalars(stmt.order_by(LopRecord.created_at.desc())).all()
    if not rows:
        return {"count": 0, "data": []}

    emp_ids = list({l.employee_id for l in rows})
    emp_map: dict[str, Employee] = {
        e.id: e for e in db.scalars(select(Employee).where(Employee.id.in_(emp_ids))).all()
    }
    sal_map: dict[str, SalaryStructure] = {}
    for s in db.scalars(
        select(SalaryStructure)
        .where(SalaryStructure.employee_id.in_(emp_ids), SalaryStructure.status == "Active")
        .order_by(SalaryStructure.effective_from.desc(), SalaryStructure.created_at.desc())
    ).all():
        sal_map.setdefault(s.employee_id, s)

    items = [_serialize_lop(l, emp=emp_map.get(l.employee_id), sal=sal_map.get(l.employee_id)) for l in rows]
    return {"count": len(items), "data": items}


@router.post("/payroll/lop", status_code=status.HTTP_201_CREATED)
def create_lop_record(
    payload: LopCreate,
    user: CurrentUser = Depends(require_permission("Payroll", "Edit Salary Details")),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    employee_id = _require_payroll_employee(db, user, payload.employeeId)
    if payload.toDate < payload.fromDate:
        raise AppError(status.HTTP_400_BAD_REQUEST, "toDate cannot be before fromDate.")

    emp = db.get(Employee, employee_id)
    sal = db.scalars(
        select(SalaryStructure).where(
            SalaryStructure.tenant_id == tenant_id,
            SalaryStructure.employee_id == employee_id,
            SalaryStructure.status == "Active",
        )
        .order_by(SalaryStructure.effective_from.desc(), SalaryStructure.created_at.desc())
    ).first()
    monthly_gross = _resolve_employee_monthly_gross(emp, sal)
    days_dec = q2(payload.days)
    if monthly_gross > ZERO:
        daily_rate = q2(monthly_gross / Decimal("30"))
        deduction = q2(daily_rate * days_dec)
    elif payload.dailyRate and q2(payload.dailyRate) > ZERO:
        daily_rate = q2(payload.dailyRate)
        deduction = q2(daily_rate * days_dec)
    else:
        deduction = q2(payload.deductionAmount or 0)
        daily_rate = q2(deduction / days_dec) if days_dec > ZERO else ZERO

    now = now_iso()
    can_direct_approve = bool(payload.directApprove and _role(user) in _PAYROLL_ADMIN_ROLES | {"MANAGER"})
    initial_status = "Approved" if can_direct_approve else "Pending"
    rec = LopRecord(
        id=f"LOP_{secrets.token_hex(4)}",
        tenant_id=tenant_id,
        employee_id=employee_id,
        employee_name=payload.employeeName or (emp.name if emp else employee_id),
        department=payload.department or (emp.department if emp else "General"),
        payroll_month=normalize_pay_period(payload.payrollMonth.strip()),
        from_date=payload.fromDate.strip(),
        to_date=payload.toDate.strip(),
        days=float(days_dec),
        lop_type=payload.lopType.strip(),
        reason=payload.reason,
        daily_rate=daily_rate,
        deduction_amount=float(deduction),
        status=initial_status,
        reviewed_by=user.employee_id if can_direct_approve else None,
        reviewed_comment=(payload.remarks or "").strip() or None,
        approved_at=now if can_direct_approve else None,
        created_at=now,
        updated_at=now,
    )
    db.add(rec)
    record_payroll_audit(
        db,
        action="LOP_CREATED_APPROVED" if can_direct_approve else "LOP_CREATED",
        actor_id=user.employee_id,
        actor_name=user.email,
        actor_role=user.role,
        target_id=rec.id,
        target_name=rec.employee_name or employee_id,
        details={"days": float(days_dec), "payrollMonth": rec.payroll_month, "deductionAmount": float(deduction)},
    )
    db.commit()
    return {"success": True, "id": rec.id, "data": _serialize_lop(rec, emp=emp, sal=sal)}


@router.patch("/payroll/lop/{lop_id}")
def review_lop_record(
    lop_id: str,
    payload: LopUpdate,
    user: CurrentUser = Depends(require_permission("Payroll", "Edit Salary Details")),
    db: Session = Depends(get_db),
):
    rec = db.get(LopRecord, lop_id)
    if not rec or rec.employee_id not in _payroll_employee_ids(db, user):
        raise AppError(status.HTTP_404_NOT_FOUND, "LOP record not found.")
    next_status = payload.status.strip().title()
    if next_status == "Pending Approval":
        next_status = "Pending"
    if next_status not in {"Approved", "Rejected", "Cancelled", "Pending"}:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Invalid LOP status.")
    rec.status = next_status
    rec.reviewed_by = user.employee_id
    if payload.comment is not None:
        rec.reviewed_comment = payload.comment
    rec.updated_at = now_iso()
    if next_status == "Approved":
        rec.approved_at = rec.updated_at
    emp = db.get(Employee, rec.employee_id)
    sal = db.scalars(
        select(SalaryStructure)
        .where(SalaryStructure.employee_id == rec.employee_id, SalaryStructure.status == "Active")
        .order_by(SalaryStructure.effective_from.desc(), SalaryStructure.created_at.desc())
    ).first()
    record_payroll_audit(
        db,
        action=f"LOP_{next_status.upper()}",
        actor_id=user.employee_id,
        actor_name=user.email,
        actor_role=user.role,
        target_id=rec.id,
        target_name=rec.employee_id,
        details={"status": next_status, "comment": payload.comment},
    )
    db.commit()
    return {"success": True, "data": _serialize_lop(rec, emp=emp, sal=sal)}


# ============================================================
# 5. BENEFITS CONFIGURATION & EMPLOYEE ASSIGNMENTS
# ============================================================


@router.get("/benefits")
def get_benefits_config(
    companyId: str = Query(default="NEX-IND"),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    cid = companyId.strip() or "NEX-IND"
    cfg = db.scalars(
        select(BenefitConfig).where(
            BenefitConfig.company_id == cid,
            BenefitConfig.tenant_id == tenant_id,
        )
    ).first() or db.get(BenefitConfig, f"{tenant_id}::{cid}")
    return {
        "success": True,
        "companyId": cid,
        "activeKeys": json.loads(cfg.active_keys_json) if cfg else [],
    }


@router.put("/benefits")
def save_benefits_config(
    payload: BenefitsUpdate,
    user: CurrentUser = Depends(require_permission("Payroll", "Manage Salary Structures")),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    raw_cid = payload.companyId.strip() or "NEX-IND"
    cfg = db.scalars(
        select(BenefitConfig).where(
            BenefitConfig.company_id == raw_cid,
            BenefitConfig.tenant_id == tenant_id,
        )
    ).first()
    now_str = now_iso()
    if cfg:
        cfg.active_keys_json = json.dumps(payload.activeKeys)
        cfg.updated_by = user.employee_id
        cfg.updated_at = now_str
    else:
        existing_pk = db.get(BenefitConfig, raw_cid)
        if existing_pk and existing_pk.tenant_id != tenant_id:
            scoped_cid = f"{tenant_id}::{raw_cid}"
            cfg = db.get(BenefitConfig, scoped_cid)
            if cfg:
                cfg.active_keys_json = json.dumps(payload.activeKeys)
                cfg.updated_by = user.employee_id
                cfg.updated_at = now_str
            else:
                db.add(
                    BenefitConfig(
                        company_id=scoped_cid,
                        tenant_id=tenant_id,
                        active_keys_json=json.dumps(payload.activeKeys),
                        updated_by=user.employee_id,
                        updated_at=now_str,
                    )
                )
        else:
            db.add(
                BenefitConfig(
                    company_id=raw_cid,
                    tenant_id=tenant_id,
                    active_keys_json=json.dumps(payload.activeKeys),
                    updated_by=user.employee_id,
                    updated_at=now_str,
                )
            )
    db.commit()
    return {"success": True, "companyId": raw_cid, "activeKeys": payload.activeKeys}


@router.get("/payroll/benefits/assignments")
def list_benefit_assignments(
    employeeId: str | None = Query(default=None),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _deny_it_admin_salary(user)
    tenant_id = require_verified_tenant_context(db, user)
    stmt = select(EmployeeBenefitAssignment).where(EmployeeBenefitAssignment.tenant_id == tenant_id)
    if _role(user) not in _PAYROLL_ADMIN_ROLES:
        stmt = stmt.where(EmployeeBenefitAssignment.employee_id == user.employee_id)
    elif employeeId:
        stmt = stmt.where(EmployeeBenefitAssignment.employee_id == employeeId.strip())
    rows = db.scalars(stmt.order_by(EmployeeBenefitAssignment.created_at.desc())).all()
    return {"count": len(rows), "data": [_serialize_benefit_assignment(b) for b in rows]}


@router.post("/payroll/benefits/assignments", status_code=status.HTTP_201_CREATED)
def create_benefit_assignment(
    payload: BenefitAssignmentCreate,
    user: CurrentUser = Depends(require_payroll_admin),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    emp = _require_tenant_employee(db, tenant_id, payload.employeeId)
    if (emp.role or "").strip().upper() == "SUPER_ADMIN":
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "Super Admin platform accounts cannot be assigned an employee salary structure.",
        )
    now = now_iso()
    rec = EmployeeBenefitAssignment(
        id=f"BEN_{secrets.token_hex(4)}",
        tenant_id=tenant_id,
        employee_id=emp.id,
        benefit_key=payload.benefitKey.strip(),
        benefit_name=payload.benefitName.strip(),
        category=payload.category.strip().title(),
        amount=q2(payload.amount),
        is_taxable=payload.isTaxable,
        effective_from=payload.effectiveFrom.strip(),
        effective_to=payload.effectiveTo.strip() if payload.effectiveTo else None,
        status="Active",
        notes=payload.notes,
        assigned_by=user.employee_id,
        created_at=now,
        updated_at=now,
    )
    db.add(rec)
    record_payroll_audit(
        db,
        action="BENEFIT_ASSIGNED",
        actor_id=user.employee_id,
        actor_name=user.email,
        actor_role=user.role,
        target_id=rec.id,
        target_name=emp.name,
        details={"benefitKey": rec.benefit_key, "amount": float(rec.amount)},
    )
    db.commit()
    return {"success": True, "id": rec.id, "data": _serialize_benefit_assignment(rec)}


@router.patch("/payroll/benefits/assignments/{assignment_id}")
def update_benefit_assignment(
    assignment_id: str,
    payload: BenefitAssignmentUpdate,
    user: CurrentUser = Depends(require_payroll_admin),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    rec = db.get(EmployeeBenefitAssignment, assignment_id)
    if not rec or rec.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Benefit assignment not found.")
    if payload.amount is not None:
        rec.amount = q2(payload.amount)
    if payload.status is not None:
        rec.status = payload.status.strip().title()
    if payload.effectiveTo is not None:
        rec.effective_to = payload.effectiveTo.strip() or None
    if payload.notes is not None:
        rec.notes = payload.notes
    rec.updated_at = now_iso()
    db.commit()
    return {"success": True, "data": _serialize_benefit_assignment(rec)}


# ============================================================
# 6. BONUS & INCENTIVE MANAGEMENT
# ============================================================


@router.get("/payroll/bonuses")
def list_bonuses(
    payCycle: str | None = Query(default=None),
    user: CurrentUser = Depends(require_payroll_admin),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    stmt = select(BonusBatch).where(BonusBatch.tenant_id == tenant_id)
    if payCycle:
        stmt = stmt.where(func.lower(func.trim(BonusBatch.pay_cycle)) == payCycle.strip().lower())
    batches = db.scalars(stmt.order_by(BonusBatch.created_at.desc())).all()
    batch_ids = [b.id for b in batches]
    items_by_batch: dict[str, list[BonusItem]] = {}
    if batch_ids:
        for i in db.scalars(select(BonusItem).where(BonusItem.batch_id.in_(batch_ids))).all():
            items_by_batch.setdefault(i.batch_id, []).append(i)
    return {
        "count": len(batches),
        "data": [_serialize_bonus_batch(b, items_by_batch.get(b.id, [])) for b in batches],
    }


@router.get("/payroll/bonuses/{bonus_id}")
def get_bonus(
    bonus_id: str,
    user: CurrentUser = Depends(require_payroll_admin),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    batch = db.get(BonusBatch, bonus_id)
    if not batch or batch.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Bonus batch not found.")
    items = list(db.scalars(select(BonusItem).where(BonusItem.batch_id == batch.id)).all())
    return {"success": True, "data": _serialize_bonus_batch(batch, items)}


def _build_bonus_items(db: Session, tenant_id: str, batch_id: str, item_inputs: list[BonusItemInput]) -> tuple[list[BonusItem], Decimal, Decimal, Decimal]:
    total_amt = ZERO
    total_tds = ZERO
    total_net = ZERO
    rows: list[BonusItem] = []
    now = now_iso()
    for inp in item_inputs:
        emp = _require_tenant_employee(db, tenant_id, inp.employeeId)
        sal = db.scalars(
            select(SalaryStructure).where(
                SalaryStructure.tenant_id == tenant_id,
                SalaryStructure.employee_id == emp.id,
                SalaryStructure.status == "Active",
            )
        ).first()
        amt = q2(inp.amount)
        tds = q2(amt * (Decimal(str(inp.tdsRatePercent)) / Decimal("100")))
        net = max(ZERO, q2(amt - tds))
        total_amt += amt
        total_tds += tds
        total_net += net
        rows.append(
            BonusItem(
                id=f"BNI_{secrets.token_hex(4)}",
                batch_id=batch_id,
                tenant_id=tenant_id,
                employee_id=emp.id,
                employee_name=emp.name,
                department=emp.department,
                basic_amount=q2(sal.basic_salary) if sal else ZERO,
                amount=amt,
                tds_amount=tds,
                net_amount=net,
                created_at=now,
            )
        )
    return rows, q2(total_amt), q2(total_tds), q2(total_net)


@router.post("/payroll/bonuses", status_code=status.HTTP_201_CREATED)
def create_bonus_batch(
    payload: BonusBatchCreate,
    user: CurrentUser = Depends(require_payroll_admin),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    now = now_iso()
    batch_id = f"BON_{secrets.token_hex(4)}"
    items, total_amt, total_tds, total_net = _build_bonus_items(db, tenant_id, batch_id, payload.items)
    initial_status = payload.status.strip().title()
    if initial_status not in {"Draft", "Pending Approval"}:
        initial_status = "Pending Approval" if total_amt > BONUS_APPROVAL_LIMIT else "Draft"

    batch = BonusBatch(
        id=batch_id,
        tenant_id=tenant_id,
        name=payload.name.strip(),
        bonus_type=payload.bonusType.strip(),
        reason=payload.reason,
        pay_cycle=payload.payCycle.strip(),
        amount_mode=payload.amountMode.strip().lower(),
        fixed_amount=q2(payload.fixedAmount),
        payment_timing=payload.paymentTiming.strip().lower(),
        payment_date=payload.paymentDate,
        total_amount=total_amt,
        total_tds=total_tds,
        total_net=total_net,
        status=initial_status,
        created_by=user.employee_id,
        created_at=now,
        updated_at=now,
    )
    db.add(batch)
    db.flush()
    for it in items:
        db.add(it)
    record_payroll_audit(
        db,
        action="BONUS_BATCH_CREATED",
        actor_id=user.employee_id,
        actor_name=user.email,
        actor_role=user.role,
        target_id=batch.id,
        target_name=batch.name,
        details={"totalAmount": float(total_amt), "payCycle": batch.pay_cycle},
    )
    db.commit()
    return {"success": True, "id": batch.id, "data": _serialize_bonus_batch(batch, items)}


@router.put("/payroll/bonuses/{bonus_id}")
def update_bonus_batch(
    bonus_id: str,
    payload: BonusBatchCreate,
    user: CurrentUser = Depends(require_payroll_admin),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    batch = db.get(BonusBatch, bonus_id)
    if not batch or batch.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Bonus batch not found.")
    if batch.status not in {"Draft", "Rejected"}:
        raise AppError(
            status.HTTP_409_CONFLICT,
            f"Bonus batches in '{batch.status}' status cannot be modified.",
        )
    for old_item in db.scalars(select(BonusItem).where(BonusItem.batch_id == batch.id)).all():
        db.delete(old_item)
    db.flush()
    items, total_amt, total_tds, total_net = _build_bonus_items(db, tenant_id, batch.id, payload.items)
    if total_amt > BONUS_APPROVAL_LIMIT and _role(user) not in {"ADMIN", "SUPER_ADMIN"}:
        batch.status = "Pending Approval"
    batch.name = payload.name.strip()
    batch.bonus_type = payload.bonusType.strip()
    batch.reason = payload.reason
    batch.pay_cycle = payload.payCycle.strip()
    batch.amount_mode = payload.amountMode.strip().lower()
    batch.fixed_amount = q2(payload.fixedAmount)
    batch.payment_timing = payload.paymentTiming.strip().lower()
    batch.payment_date = payload.paymentDate
    batch.total_amount = total_amt
    batch.total_tds = total_tds
    batch.total_net = total_net
    batch.updated_at = now_iso()
    for it in items:
        db.add(it)
    db.commit()
    return {"success": True, "data": _serialize_bonus_batch(batch, items)}


@router.patch("/payroll/bonuses/{bonus_id}/status")
def update_bonus_status(
    bonus_id: str,
    payload: BonusStatusUpdate,
    user: CurrentUser = Depends(require_payroll_admin),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    batch = db.get(BonusBatch, bonus_id)
    if not batch or batch.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Bonus batch not found.")
    target = payload.status.strip().title()
    if target not in BONUS_ALLOWED_TRANSITIONS.get(batch.status, set()):
        raise AppError(status.HTTP_409_CONFLICT, f"Cannot transition bonus batch from '{batch.status}' to '{target}'.")
    if target == "Approved" and q2(batch.total_amount) > BONUS_APPROVAL_LIMIT and _role(user) not in {"ADMIN", "SUPER_ADMIN"}:
        raise AppError(status.HTTP_403_FORBIDDEN, "Bonuses above the approval limit require Admin/Super Admin approval.")
    batch.status = target
    batch.reviewed_by = user.employee_id
    batch.reviewed_at = now_iso()
    batch.review_comment = payload.comment
    batch.updated_at = batch.reviewed_at
    record_payroll_audit(
        db,
        action=f"BONUS_STATUS_{target.upper().replace(' ', '_')}",
        actor_id=user.employee_id,
        actor_name=user.email,
        actor_role=user.role,
        target_id=batch.id,
        target_name=batch.name,
        details={"status": target, "comment": payload.comment},
    )
    db.commit()
    items = list(db.scalars(select(BonusItem).where(BonusItem.batch_id == batch.id)).all())
    return {"success": True, "data": _serialize_bonus_batch(batch, items)}


@router.delete("/payroll/bonuses/{bonus_id}")
def delete_bonus_batch(
    bonus_id: str,
    user: CurrentUser = Depends(require_payroll_admin),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    batch = db.get(BonusBatch, bonus_id)
    if not batch or batch.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Bonus batch not found.")
    if batch.status == "Paid":
        raise AppError(status.HTTP_409_CONFLICT, "Paid bonus batches cannot be deleted.")
    db.delete(batch)
    db.commit()
    return {"success": True, "id": bonus_id}


# ============================================================
# 7. REIMBURSEMENTS & ATTACHMENTS
# ============================================================


@router.get("/payroll/reimbursements")
def list_reimbursements(
    employeeId: str | None = Query(default=None),
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _deny_it_admin_salary(user)
    tenant_id = require_verified_tenant_context(db, user)
    stmt = select(Reimbursement).where(Reimbursement.tenant_id == tenant_id)
    role = _role(user)
    if role in _PAYROLL_ADMIN_ROLES:
        if employeeId:
            stmt = stmt.where(Reimbursement.employee_id == employeeId.strip())
    elif role in {"MANAGER", "TEAM_LEAD"}:
        team_ids = set(get_task_team_employee_ids(db, user)) | {user.employee_id}
        stmt = stmt.where(Reimbursement.employee_id.in_(team_ids))
    else:
        stmt = stmt.where(Reimbursement.employee_id == user.employee_id)
    rows = db.scalars(stmt.order_by(Reimbursement.created_at.desc())).all()
    att_map: dict[str, list[ReimbursementAttachment]] = {}
    if rows:
        for a in db.scalars(
            select(ReimbursementAttachment).where(ReimbursementAttachment.reimbursement_id.in_([r.id for r in rows]))
        ).all():
            att_map.setdefault(a.reimbursement_id, []).append(a)
    return {"count": len(rows), "data": [_serialize_reimbursement(r, att_map.get(r.id, [])) for r in rows]}


@router.get("/payroll/reimbursements/{reimbursement_id}")
def get_reimbursement(
    reimbursement_id: str,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    _deny_it_admin_salary(user)
    tenant_id = require_verified_tenant_context(db, user)
    rec = db.get(Reimbursement, reimbursement_id)
    if not rec or rec.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Reimbursement not found.")
    role = _role(user)
    if role not in _PAYROLL_ADMIN_ROLES and rec.employee_id != user.employee_id:
        if role not in {"MANAGER", "TEAM_LEAD"} or rec.employee_id not in set(get_task_team_employee_ids(db, user)):
            raise AppError(status.HTTP_403_FORBIDDEN, "Not authorized to view this reimbursement.")
    atts = list(db.scalars(select(ReimbursementAttachment).where(ReimbursementAttachment.reimbursement_id == rec.id)).all())
    return {"success": True, "data": _serialize_reimbursement(rec, atts)}


@router.post("/payroll/reimbursements", status_code=status.HTTP_201_CREATED)
def create_reimbursement(
    payload: ReimbursementCreate,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    # SEC-05: Reject future-dated reimbursement expense claims
    from datetime import date as _date
    exp_date_str = (payload.expenseDate or "").strip()
    if exp_date_str and exp_date_str > _date.today().isoformat():
        raise AppError(status.HTTP_400_BAD_REQUEST, "Expense date cannot be in the future.")
    emp = db.get(Employee, user.employee_id)
    now = now_iso()
    rec = Reimbursement(
        id=f"RMB_{secrets.token_hex(4)}",
        tenant_id=tenant_id,
        employee_id=user.employee_id,
        employee_name=emp.name if emp else user.email,
        department=emp.department if emp else "",
        category=payload.category.strip(),
        title=payload.title.strip(),
        description=payload.description,
        expense_date=payload.expenseDate.strip(),
        pay_period=payload.payPeriod.strip() if payload.payPeriod else None,
        amount=q2(payload.amount),
        currency=payload.currency.strip().upper() or "INR",
        status="Pending Manager" if _role(user) == "EMPLOYEE" else "Pending HR",
        include_in_payroll=payload.includeInPayroll,
        created_by=user.employee_id,
        updated_by=user.employee_id,
        created_at=now,
        updated_at=now,
    )
    db.add(rec)
    db.flush()
    import base64 as _b64
    import binascii as _binascii
    import os as _os
    import re as _re

    _MAX_REIMB_ATTACHMENTS = 5
    _MAX_REIMB_FILE_BYTES = 5 * 1024 * 1024
    _MAX_REIMB_TOTAL_BYTES = 10 * 1024 * 1024
    _ALLOWED_REIMB_MIMES = {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }

    if len(payload.attachments) > _MAX_REIMB_ATTACHMENTS:
        raise AppError(status.HTTP_400_BAD_REQUEST, f"Maximum {_MAX_REIMB_ATTACHMENTS} attachments are allowed.")

    total_att_bytes = 0
    atts: list[ReimbursementAttachment] = []
    for att in payload.attachments:
        raw_fname = _os.path.basename(str(att.fileName or "").replace("\\", "/")).strip()
        safe_fname = _re.sub(r"[^A-Za-z0-9._-]+", "_", raw_fname).strip("._")
        _, ext = _os.path.splitext(safe_fname.lower())
        if not safe_fname or ext not in _ALLOWED_REIMB_MIMES:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "Attachments must be PDF, PNG, JPG, JPEG, or WEBP files.",
            )
        expected_mime = _ALLOWED_REIMB_MIMES[ext]
        provided_mime = (att.mimeType or "").strip().lower()
        if provided_mime and provided_mime != expected_mime:
            raise AppError(status.HTTP_400_BAD_REQUEST, "Attachment MIME type does not match file extension.")
        b64_part = (att.dataBase64 or "").strip()
        if b64_part.lower().startswith("data:") and "," in b64_part:
            _, b64_part = b64_part.split(",", 1)
        try:
            raw_bytes = _b64.b64decode(b64_part.strip(), validate=True)
        except (_binascii.Error, ValueError) as exc:
            raise AppError(status.HTTP_400_BAD_REQUEST, "Invalid base64 attachment encoding.") from exc
        if not raw_bytes:
            raise AppError(status.HTTP_400_BAD_REQUEST, "Attachment file cannot be empty.")
        if len(raw_bytes) > _MAX_REIMB_FILE_BYTES:
            raise AppError(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Attachment exceeds the 5 MB per-file limit.")
        total_att_bytes += len(raw_bytes)
        if total_att_bytes > _MAX_REIMB_TOTAL_BYTES:
            raise AppError(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Total attachments exceed the 10 MB limit.")
        if ext == ".pdf" and not raw_bytes.startswith(b"%PDF-"):
            raise AppError(status.HTTP_400_BAD_REQUEST, "Invalid PDF attachment content.")
        if ext == ".png" and not raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise AppError(status.HTTP_400_BAD_REQUEST, "Invalid PNG attachment content.")
        if ext in {".jpg", ".jpeg"} and not raw_bytes.startswith(b"\xff\xd8\xff"):
            raise AppError(status.HTTP_400_BAD_REQUEST, "Invalid JPEG attachment content.")

        a = ReimbursementAttachment(
            id=f"RMA_{secrets.token_hex(4)}",
            reimbursement_id=rec.id,
            tenant_id=tenant_id,
            file_name=safe_fname[:120],
            mime_type=expected_mime,
            file_size=len(raw_bytes),
            data_base64=_b64.b64encode(raw_bytes).decode("ascii"),
            uploaded_by=user.employee_id,
            created_at=now,
        )
        db.add(a)
        atts.append(a)
    record_payroll_audit(
        db,
        action="REIMBURSEMENT_SUBMITTED",
        actor_id=user.employee_id,
        actor_name=user.email,
        actor_role=user.role,
        target_id=rec.id,
        target_name=rec.title,
        details={"amount": float(rec.amount), "category": rec.category},
    )
    db.commit()
    return {"success": True, "id": rec.id, "data": _serialize_reimbursement(rec, atts)}


@router.put("/payroll/reimbursements/{reimbursement_id}")
def update_reimbursement(
    reimbursement_id: str,
    payload: ReimbursementUpdate,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    rec = db.get(Reimbursement, reimbursement_id)
    if not rec or rec.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Reimbursement not found.")
    if rec.employee_id != user.employee_id and _role(user) not in _PAYROLL_ADMIN_ROLES:
        raise AppError(status.HTTP_403_FORBIDDEN, "Not authorized to edit this reimbursement.")
    if rec.status in {"Approved", "Paid"}:
        raise AppError(status.HTTP_409_CONFLICT, "Approved or paid reimbursements cannot be edited.")
    if rec.status == "Pending HR" and _role(user) not in _PAYROLL_ADMIN_ROLES:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "Reimbursements cannot be edited after Manager approval.",
        )
    if payload.category is not None:
        rec.category = payload.category.strip()
    if payload.title is not None:
        rec.title = payload.title.strip()
    if payload.description is not None:
        rec.description = payload.description
    if payload.expenseDate is not None:
        rec.expense_date = payload.expenseDate.strip()
    if payload.payPeriod is not None:
        rec.pay_period = payload.payPeriod.strip() or None
    if payload.amount is not None:
        rec.amount = q2(payload.amount)
    if payload.includeInPayroll is not None:
        rec.include_in_payroll = payload.includeInPayroll
    rec.updated_by = user.employee_id
    rec.updated_at = now_iso()
    db.commit()
    return {"success": True, "data": _serialize_reimbursement(rec)}


@router.patch("/payroll/reimbursements/{reimbursement_id}/status")
def update_reimbursement_status(
    reimbursement_id: str,
    payload: ReimbursementStatusUpdate,
    user: CurrentUser = Depends(authenticate),
    db: Session = Depends(get_db),
):
    tenant_id = require_verified_tenant_context(db, user)
    rec = db.get(Reimbursement, reimbursement_id)
    if not rec or rec.tenant_id != tenant_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "Reimbursement not found.")
    if rec.employee_id == user.employee_id:
        raise AppError(status.HTTP_403_FORBIDDEN, "You cannot approve or reject your own reimbursement.")

    role = _role(user)
    target = payload.status.strip().title()
    if target == "Pending Hr":
        target = "Pending HR"
    if target not in REIMBURSEMENT_ALLOWED_TRANSITIONS.get(rec.status, set()):
        raise AppError(status.HTTP_409_CONFLICT, f"Cannot transition reimbursement from '{rec.status}' to '{target}'.")

    now = now_iso()
    if role in {"MANAGER", "TEAM_LEAD"}:
        if rec.employee_id not in set(get_task_team_employee_ids(db, user)):
            raise AppError(status.HTTP_403_FORBIDDEN, "Reimbursement is outside your authorized team scope.")
        if target not in {"Pending Hr", "Pending HR", "Rejected"}:
            raise AppError(status.HTTP_403_FORBIDDEN, "Managers can only forward claims to HR or reject them.")
        target = "Pending HR" if target in {"Pending Hr", "Pending HR"} else "Rejected"
        rec.manager_reviewed_by = user.employee_id
        rec.manager_reviewed_at = now
    elif role in _PAYROLL_ADMIN_ROLES:
        rec.hr_reviewed_by = user.employee_id
        rec.hr_reviewed_at = now
    else:
        raise AppError(status.HTTP_403_FORBIDDEN, "Not authorized to review reimbursements.")

    if target == "Rejected" and not (payload.reason or "").strip():
        raise AppError(status.HTTP_400_BAD_REQUEST, "Rejection reason is required.")
    if target == "Rejected":
        rec.rejection_reason = (payload.reason or "").strip()
    if target == "Paid":
        rec.paid_at = now
        rec.payment_reference = (payload.paymentReference or "").strip() or None

    rec.status = target
    rec.updated_by = user.employee_id
    rec.updated_at = now
    record_payroll_audit(
        db,
        action=f"REIMBURSEMENT_{target.upper().replace(' ', '_')}",
        actor_id=user.employee_id,
        actor_name=user.email,
        actor_role=user.role,
        target_id=rec.id,
        target_name=rec.title,
        details={"status": target, "reason": payload.reason},
    )
    db.commit()
    return {"success": True, "data": _serialize_reimbursement(rec)}
