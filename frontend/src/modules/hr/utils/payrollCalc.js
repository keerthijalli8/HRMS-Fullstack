/**
 * Payroll policy defaults and salary calculation helpers.
 * Mirrors backend/app/services/payroll_service.py DEFAULT_POLICY & formulas.
 */

export const POLICY = {
  basicPercentOfCTC: 0.5,
  hraPercentOfBasic: 0.4,
  conveyance: 1600,
  pfRate: 0.12,
  pfWageCeiling: 15000,
  gratuityRate: 15 / 26 / 12,
  insuranceAnnual: 12000,
  lopDivisor: 30,
  standardDeduction: 75000,
  rebateLimitTaxable: 1200000,
  cess: 0.04,
};

export function lpaToCTC(lpa) {
  const numeric = Number(lpa);
  if (!Number.isFinite(numeric) || numeric <= 0) return 0;
  return Math.round(numeric * 100000);
}

export function professionalTaxTelangana(monthlyGross) {
  const gross = Number(monthlyGross) || 0;
  if (gross <= 15000) return 0;
  if (gross <= 20000) return 150;
  return 200;
}

export function annualTaxNewRegime(annualGross, policyOverrides = {}) {
  const p = { ...POLICY, ...policyOverrides };
  const gross = Number(annualGross) || 0;
  const taxable = Math.max(0, gross - p.standardDeduction);
  if (taxable <= p.rebateLimitTaxable) return 0;

  const slabs = [
    [400000, 0],
    [800000, 0.05],
    [1200000, 0.1],
    [1600000, 0.15],
    [2000000, 0.2],
    [2400000, 0.25],
    [Infinity, 0.3],
  ];

  let tax = 0;
  let prev = 0;
  for (const [upto, rate] of slabs) {
    if (taxable > prev) {
      tax += (Math.min(taxable, upto) - prev) * rate;
    }
    if (upto === Infinity) break;
    prev = upto;
  }

  return Math.round(tax * (1 + p.cess));
}

export function computeStructure(annualCTC, overrides = {}) {
  const p = { ...POLICY, ...overrides };
  const annual = Math.max(0, Number(annualCTC) || 0);
  const monthlyCTC = Math.round(annual / 12);

  const basic = Math.round(monthlyCTC * p.basicPercentOfCTC);
  const hra = Math.round(basic * p.hraPercentOfBasic);
  const conveyance = annual > 0 ? p.conveyance : 0;

  const pfWage = overrides.pfOnActual
    ? basic
    : Math.min(basic, p.pfWageCeiling);
  const employerPF =
    annual > 0 && (overrides.pfApplicable ?? true)
      ? Math.round(pfWage * p.pfRate)
      : 0;
  const gratuity = annual > 0 ? Math.round(basic * p.gratuityRate) : 0;
  const insurance = annual > 0 ? Math.round(p.insuranceAnnual / 12) : 0;

  const specialAllowance = Math.max(
    0,
    monthlyCTC - (basic + hra + conveyance + employerPF + gratuity + insurance)
  );
  const grossMonthly = basic + hra + conveyance + specialAllowance;

  return {
    annualCTC: annual,
    monthlyCTC,
    basic,
    hra,
    conveyance,
    specialAllowance,
    grossMonthly,
    employerPF,
    gratuity,
    insurance,
  };
}

export function computeMonthlyPayroll(structure = {}, options = {}) {
  const {
    lopDays = 0,
    bonus = 0,
    pfApplicable = true,
    ptApplicable = true,
    pfOnActual = false,
  } = options;

  const basic = Math.max(0, Number(structure.basic) || 0);
  const hra = Math.max(0, Number(structure.hra) || 0);
  const conveyance = Math.max(0, Number(structure.conveyance) || 0);
  const specialAllowance = Math.max(0, Number(structure.specialAllowance) || 0);
  const fixedGross =
    Number(structure.grossMonthly) ||
    basic + hra + conveyance + specialAllowance;

  const bonusAmt = Math.max(0, Number(bonus) || 0);
  const grossSalary = fixedGross + bonusAmt;

  const lopCount = Math.max(0, Number(lopDays) || 0);
  const lopDeduction =
    lopCount > 0
      ? Math.round((fixedGross / POLICY.lopDivisor) * lopCount)
      : 0;

  const pfWage = pfOnActual ? basic : Math.min(basic, POLICY.pfWageCeiling);
  const pfDeduction = pfApplicable ? Math.round(pfWage * POLICY.pfRate) : 0;
  const ptDeduction = ptApplicable ? professionalTaxTelangana(fixedGross) : 0;

  const annualProjected = fixedGross * 12 + bonusAmt;
  const tdsDeduction = Math.round(annualTaxNewRegime(annualProjected) / 12);

  const deductions = lopDeduction + pfDeduction + ptDeduction + tdsDeduction;
  const netPayable = Math.max(0, grossSalary - deductions);

  return {
    fixedGross,
    grossSalary,
    lopDays: lopCount,
    lopDeduction,
    pfDeduction,
    ptDeduction,
    tdsDeduction,
    deductions,
    netPayable,
  };
}
