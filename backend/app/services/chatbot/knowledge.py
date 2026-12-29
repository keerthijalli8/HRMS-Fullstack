"""Curated application guidance verified against the active web routes and existing API rules.

Only named entries can be retrieved. No arbitrary file paths or database text enter prompts.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Guide:
    answer: str
    source: str


GUIDES = {
    "add_employee_help": {
        "admin": Guide("Open Employees and choose Add Employee. Complete the required identity, work email, department, designation and role fields. Review the organization and permissions, then save through the form.", "Admin Employees page; employee creation permission and validation"),
        "hr": Guide("Open Employee Management and choose Add New Employee. Complete the required profile and employment fields, confirm the department and role, and save through the form.", "HR EmployeeManagement and AddEmployeeModal; employee creation API"),
        "it-admin": Guide("Open Accounts to manage authorized employee accounts. If the employee creation action is available under your permissions, complete its required fields and submit through the form.", "IT Accounts page; Employees/Add Employee policy"),
    },
    "leave_help": {"default": Guide("Open your Leave page (or the Leave view in My Space). Choose the leave application action, enter the type and dates, and submit the form. Track the decision in the same workspace.", "My Leave and role-specific leave screens; leave submission/approval API")},
    "payslip_help": {"default": Guide("Open Payslips or Payroll and select the required pay period. You may download the official personal PDF after its pay run is approved, locked or paid.", "MyPayslips and Employee Payroll pages; released-pay-run access checks")},
}


def get_guide(intent: str, dashboard: str) -> Guide:
    choices = GUIDES[intent]
    return choices.get(dashboard) or choices["default"]
