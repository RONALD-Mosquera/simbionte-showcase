import type {
  BaselineMonth,
  BaselineSummary,
  BaselineTargetMonth,
  BaselineWarning,
} from '@/services/api';

export const SPANISH_MONTH_NAMES: Record<number, string> = {
  1: 'Enero',
  2: 'Febrero',
  3: 'Marzo',
  4: 'Abril',
  5: 'Mayo',
  6: 'Junio',
  7: 'Julio',
  8: 'Agosto',
  9: 'Septiembre',
  10: 'Octubre',
  11: 'Noviembre',
  12: 'Diciembre',
};

export const SPANISH_MONTH_SHORT: Record<number, string> = {
  1: 'Ene',
  2: 'Feb',
  3: 'Mar',
  4: 'Abr',
  5: 'May',
  6: 'Jun',
  7: 'Jul',
  8: 'Ago',
  9: 'Sep',
  10: 'Oct',
  11: 'Nov',
  12: 'Dic',
};

export type BaselineNumericField =
  | 'total_sales'
  | 'sales_sala'
  | 'sales_delivery'
  | 'sales_other'
  | 'iva_repercutido'
  | 'fb_purchases'
  | 'food_purchases'
  | 'beverage_purchases'
  | 'inventory_variation'
  | 'estimated_waste'
  | 'labor_gross_salaries'
  | 'labor_kitchen_cost'
  | 'labor_sala_cost'
  | 'labor_management_cost'
  | 'labor_social_security'
  | 'labor_other_costs'
  | 'fixed_rent_costs'
  | 'electricity_cost'
  | 'gas_water_cost'
  | 'tpv_delivery_commissions'
  | 'advisory_software_cost'
  | 'insurance_maintenance_cost'
  | 'other_fixed_costs'
  | 'tax_obligations'
  | 'tax_mod_303'
  | 'tax_mod_111'
  | 'tax_mod_115'
  | 'tax_mod_130_202'
  | 'loan_debt_payments'
  | 'closing_bank_balance'
  | 'opening_days';

export interface BaselineRowDefinition {
  key: BaselineNumericField;
  label: string;
  block: '1. Ingresos' | '2. Compras F&B' | '3. Personal' | '4. Costes Fijos' | '5. Impuestos AEAT' | '6. Tesorería';
  tier: 'tier1' | 'tier2';
  unit: 'EUR' | 'DAYS';
  allowNegative?: boolean;
  requiredForConfirm?: boolean;
  hint?: string;
}

export const BASELINE_ROW_DEFINITIONS: readonly BaselineRowDefinition[] = [
  // Tier 1 Express (3 min)
  {
    key: 'total_sales',
    label: 'Ventas Netas (Base sin IVA)',
    block: '1. Ingresos',
    tier: 'tier1',
    unit: 'EUR',
    requiredForConfirm: true,
    hint: 'Facturación mensual sin IVA',
  },
  {
    key: 'iva_repercutido',
    label: 'IVA Repercutido',
    block: '1. Ingresos',
    tier: 'tier1',
    unit: 'EUR',
    hint: 'Habitual 8%–12% en hostelería',
  },
  {
    key: 'fb_purchases',
    label: 'Compras F&B (Sin IVA)',
    block: '2. Compras F&B',
    tier: 'tier1',
    unit: 'EUR',
    hint: 'Materia prima cocina + bebida',
  },
  {
    key: 'estimated_waste',
    label: 'Merma Estimada',
    block: '2. Compras F&B',
    tier: 'tier1',
    unit: 'EUR',
    hint: 'Estándar sectorial ~3,5% compras',
  },
  {
    key: 'labor_gross_salaries',
    label: 'Salarios Brutos Totales',
    block: '3. Personal',
    tier: 'tier1',
    unit: 'EUR',
    hint: 'Bruto nóminas (sin SS empresa)',
  },
  {
    key: 'labor_social_security',
    label: 'Seguridad Social Empresa',
    block: '3. Personal',
    tier: 'tier1',
    unit: 'EUR',
    hint: 'Habitual 26%–38% del bruto',
  },
  {
    key: 'fixed_rent_costs',
    label: 'Alquiler Local (Base)',
    block: '4. Costes Fijos',
    tier: 'tier1',
    unit: 'EUR',
  },
  {
    key: 'electricity_cost',
    label: 'Electricidad',
    block: '4. Costes Fijos',
    tier: 'tier1',
    unit: 'EUR',
  },
  {
    key: 'gas_water_cost',
    label: 'Gas, Agua y Suministros',
    block: '4. Costes Fijos',
    tier: 'tier1',
    unit: 'EUR',
  },
  {
    key: 'tax_obligations',
    label: 'Impuestos AEAT Liquidados',
    block: '5. Impuestos AEAT',
    tier: 'tier1',
    unit: 'EUR',
    hint: 'Suma mensual estimada Mod. 303/111/115',
  },
  {
    key: 'closing_bank_balance',
    label: 'Saldo Bancario Cierre Mes',
    block: '6. Tesorería',
    tier: 'tier1',
    unit: 'EUR',
  },
  {
    key: 'opening_days',
    label: 'Días de Apertura al Mes',
    block: '6. Tesorería',
    tier: 'tier1',
    unit: 'DAYS',
    hint: 'Entero entre 1 y 31 (def. 26)',
  },

  // Tier 2 Desglose Gestoría / Modelos AEAT
  {
    key: 'sales_sala',
    label: 'Ventas Sala / Barra',
    block: '1. Ingresos',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'sales_delivery',
    label: 'Ventas Delivery / Take Away',
    block: '1. Ingresos',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'sales_other',
    label: 'Otros Ingresos Operativos',
    block: '1. Ingresos',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'food_purchases',
    label: 'Compras Comida (Food)',
    block: '2. Compras F&B',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'beverage_purchases',
    label: 'Compras Bebida (Beverage)',
    block: '2. Compras F&B',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'inventory_variation',
    label: 'Variación Existencias (+/-)',
    block: '2. Compras F&B',
    tier: 'tier2',
    unit: 'EUR',
    allowNegative: true,
    hint: 'Acepta negativos si subió tu stock final',
  },
  {
    key: 'labor_kitchen_cost',
    label: 'Desglose Personal Cocina',
    block: '3. Personal',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'labor_sala_cost',
    label: 'Desglose Personal Sala / Barra',
    block: '3. Personal',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'labor_management_cost',
    label: 'Desglose Dirección / Reparto',
    block: '3. Personal',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'labor_other_costs',
    label: 'Otros Costes Laborales',
    block: '3. Personal',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'tpv_delivery_commissions',
    label: 'Comisiones TPV y Delivery',
    block: '4. Costes Fijos',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'advisory_software_cost',
    label: 'Gestoría y Software',
    block: '4. Costes Fijos',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'insurance_maintenance_cost',
    label: 'Seguros y Mantenimiento',
    block: '4. Costes Fijos',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'other_fixed_costs',
    label: 'Otros Costes Fijos',
    block: '4. Costes Fijos',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'tax_mod_303',
    label: 'Modelo 303 — IVA',
    block: '5. Impuestos AEAT',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'tax_mod_111',
    label: 'Modelo 111 — IRPF Nóminas/Prof.',
    block: '5. Impuestos AEAT',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'tax_mod_115',
    label: 'Modelo 115 — IRPF Alquiler',
    block: '5. Impuestos AEAT',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'tax_mod_130_202',
    label: 'Modelo 130/202 — Pago Fraccionado',
    block: '5. Impuestos AEAT',
    tier: 'tier2',
    unit: 'EUR',
  },
  {
    key: 'loan_debt_payments',
    label: 'Cuotas Préstamos / ICO / Leasing',
    block: '6. Tesorería',
    tier: 'tier2',
    unit: 'EUR',
  },
];

export const ALL_BASELINE_ECONOMIC_FIELDS: readonly Exclude<BaselineNumericField, 'opening_days'>[] =
  BASELINE_ROW_DEFINITIONS.filter((r) => r.key !== 'opening_days').map(
    (r) => r.key as Exclude<BaselineNumericField, 'opening_days'>
  );

export function round2(val: number): number {
  return Math.round((val + Number.EPSILON) * 100) / 100;
}

/**
 * Parsea números en formato español ("25.000,50", "-350,25") o inglés ("26,500.25", "1200.50").
 * Devuelve `null` si está vacío y `NaN` si tiene caracteres no numéricos inválidos.
 */
export function parseLocaleDecimal(raw: string | number | null | undefined): number | null {
  if (raw === null || raw === undefined) return null;
  if (typeof raw === 'number') {
    return Number.isFinite(raw) ? round2(raw) : NaN;
  }
  const trimmed = String(raw).trim().replace(/€/g, '').replace(/\s+/g, '');
  if (!trimmed) return null;

  let normalized = trimmed;
  const hasComma = normalized.includes(',');
  const hasDot = normalized.includes('.');

  if (hasComma && hasDot) {
    if (normalized.lastIndexOf(',') > normalized.lastIndexOf('.')) {
      normalized = normalized.replace(/\./g, '').replace(',', '.');
    } else {
      normalized = normalized.replace(/,/g, '');
    }
  } else if (hasComma) {
    const parts = normalized.split(',');
    if (parts.length === 2 && parts[1].length <= 2) {
      normalized = normalized.replace(',', '.');
    } else if (parts.length === 2 && parts[1].length === 3 && parts[0].replace('-', '').length <= 3) {
      normalized = normalized.replace(',', '.');
    } else {
      normalized = normalized.replace(/,/g, '');
    }
  }

  if (!/^-?\d+(?:\.\d+)?$/.test(normalized)) {
    return NaN;
  }
  const parsed = Number(normalized);
  return Number.isFinite(parsed) ? round2(parsed) : NaN;
}

export function formatDecimalInput(raw: string | number | null | undefined): string {
  if (raw === null || raw === undefined || raw === '') return '';
  const num = parseLocaleDecimal(raw);
  if (num === null || Number.isNaN(num)) return String(raw);
  return num.toFixed(2);
}

export function formatEur(value: number | null | undefined): string {
  const num = typeof value === 'number' && Number.isFinite(value) ? value : 0;
  return new Intl.NumberFormat('es-ES', {
    style: 'currency',
    currency: 'EUR',
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(num);
}

export function getTargetThreeMonths(refDate = new Date()): BaselineTargetMonth[] {
  let year = refDate.getFullYear();
  let month = refDate.getMonth() + 1;

  const desc: Array<[number, number]> = [];
  for (let i = 0; i < 3; i += 1) {
    month -= 1;
    if (month === 0) {
      month = 12;
      year -= 1;
    }
    desc.push([year, month]);
  }
  const asc = desc.reverse();
  const slots = ['M-3', 'M-2', 'M-1'];

  return asc.map(([y, m], idx) => ({
    slot: slots[idx],
    period_year: y,
    period_month: m,
    period_key: `${y}-${String(m).padStart(2, '0')}`,
    label: `${SPANISH_MONTH_NAMES[m]} ${y}`,
    short_label: `${SPANISH_MONTH_SHORT[m]} ${y}`,
  }));
}

function n0(raw: string | number | null | undefined): number {
  const parsed = parseLocaleDecimal(raw);
  return parsed === null || Number.isNaN(parsed) ? 0 : parsed;
}

function nOpt(raw: string | number | null | undefined): number | null {
  const parsed = parseLocaleDecimal(raw);
  return parsed === null || Number.isNaN(parsed) ? null : parsed;
}

export interface ComputedMonthKPIs {
  sales: number;
  fbPurchases: number;
  effectiveCogs: number;
  grossSalaries: number;
  totalLabor: number;
  totalOpex: number;
  totalTaxes: number;
  foodCostRatio: number;
  laborCostRatio: number;
  primeCostRatio: number;
  grossMarginPct: number;
  breakEvenMonthly: number;
  breakEvenDaily: number;
  netOperatingEstimate: number;
}

export function computeMonthKPIs(row: Partial<BaselineMonth>): ComputedMonthKPIs {
  const sales = n0(row.total_sales);
  const fbDirect = nOpt(row.fb_purchases);
  const fbPurchases = fbDirect !== null ? fbDirect : n0(row.food_purchases) + n0(row.beverage_purchases);
  const effectiveCogs = Math.max(0, fbPurchases + n0(row.inventory_variation));

  const grossDirect = nOpt(row.labor_gross_salaries);
  const grossSalaries =
    grossDirect !== null
      ? grossDirect
      : n0(row.labor_kitchen_cost) + n0(row.labor_sala_cost) + n0(row.labor_management_cost);
  const totalLabor = grossSalaries + n0(row.labor_social_security) + n0(row.labor_other_costs);

  const totalOpex =
    n0(row.fixed_rent_costs) +
    n0(row.electricity_cost) +
    n0(row.gas_water_cost) +
    n0(row.tpv_delivery_commissions) +
    n0(row.advisory_software_cost) +
    n0(row.insurance_maintenance_cost) +
    n0(row.other_fixed_costs);

  const taxDirect = nOpt(row.tax_obligations);
  const totalTaxes =
    taxDirect !== null
      ? taxDirect
      : n0(row.tax_mod_303) + n0(row.tax_mod_111) + n0(row.tax_mod_115) + n0(row.tax_mod_130_202);

  const openingDays = Number(row.opening_days || 26);

  if (sales <= 0) {
    return {
      sales: 0,
      fbPurchases: round2(fbPurchases),
      effectiveCogs: round2(effectiveCogs),
      grossSalaries: round2(grossSalaries),
      totalLabor: round2(totalLabor),
      totalOpex: round2(totalOpex),
      totalTaxes: round2(totalTaxes),
      foodCostRatio: 0,
      laborCostRatio: 0,
      primeCostRatio: 0,
      grossMarginPct: 0,
      breakEvenMonthly: 0,
      breakEvenDaily: 0,
      netOperatingEstimate: round2(sales - effectiveCogs - totalLabor - totalOpex),
    };
  }

  const foodCostRatio = round2((effectiveCogs / sales) * 100);
  const laborCostRatio = round2((totalLabor / sales) * 100);
  const primeCostRatio = round2(((effectiveCogs + totalLabor) / sales) * 100);
  const grossMarginPct = round2(((sales - effectiveCogs) / sales) * 100);

  const contribRatio = 1 - effectiveCogs / sales;
  const breakEvenMonthly = contribRatio > 0 ? round2((totalLabor + totalOpex) / contribRatio) : 0;
  const breakEvenDaily = openingDays > 0 ? round2(breakEvenMonthly / openingDays) : 0;

  return {
    sales: round2(sales),
    fbPurchases: round2(fbPurchases),
    effectiveCogs: round2(effectiveCogs),
    grossSalaries: round2(grossSalaries),
    totalLabor: round2(totalLabor),
    totalOpex: round2(totalOpex),
    totalTaxes: round2(totalTaxes),
    foodCostRatio,
    laborCostRatio,
    primeCostRatio,
    grossMarginPct,
    breakEvenMonthly,
    breakEvenDaily,
    netOperatingEstimate: round2(sales - effectiveCogs - totalLabor - totalOpex),
  };
}

export function computeSummaryFromMonths(months: Partial<BaselineMonth>[]): BaselineSummary {
  const active = months.filter((m) => {
    const k = computeMonthKPIs(m);
    return k.sales > 0 || k.effectiveCogs > 0 || k.totalLabor > 0 || k.totalOpex > 0;
  });
  if (active.length === 0) {
    return {
      months_count: 0,
      confirmed_count: 0,
      total_sales_3m: 0,
      avg_monthly_sales: 0,
      sales_trend_pct: 0,
      food_cost_ratio: 0,
      labor_cost_ratio: 0,
      prime_cost_ratio: 0,
      gross_margin_pct: 0,
      break_even_monthly: 0,
      break_even_daily: 0,
      aeat_weekly_reserve: 0,
      monthly_leak_vs_60_pct: 0,
    };
  }

  const ordered = [...active].sort((a, b) =>
    a.period_year !== b.period_year
      ? (a.period_year || 0) - (b.period_year || 0)
      : (a.period_month || 0) - (b.period_month || 0)
  );
  const count = ordered.length;
  const kpisList = ordered.map(computeMonthKPIs);

  const totalSales = kpisList.reduce((acc, k) => acc + k.sales, 0);
  const totalCogs = kpisList.reduce((acc, k) => acc + k.effectiveCogs, 0);
  const totalLabor = kpisList.reduce((acc, k) => acc + k.totalLabor, 0);
  const totalOpex = kpisList.reduce((acc, k) => acc + k.totalOpex, 0);
  const avgDays = ordered.reduce((acc, m) => acc + Number(m.opening_days || 26), 0) / count;
  const avgSales = round2(totalSales / count);

  const foodPct = totalSales > 0 ? round2((totalCogs / totalSales) * 100) : 0;
  const laborPct = totalSales > 0 ? round2((totalLabor / totalSales) * 100) : 0;
  const primePct = totalSales > 0 ? round2(((totalCogs + totalLabor) / totalSales) * 100) : 0;
  const grossMarginPct = totalSales > 0 ? round2(((totalSales - totalCogs) / totalSales) * 100) : 0;

  let beMonthly = 0;
  let beDaily = 0;
  if (totalSales > 0) {
    const contrib = 1 - totalCogs / totalSales;
    if (contrib > 0) {
      beMonthly = round2(((totalLabor + totalOpex) / count) / contrib);
      beDaily = avgDays > 0 ? round2(beMonthly / avgDays) : 0;
    }
  }

  let salesTrend = 0;
  if (ordered.length >= 2) {
    const firstS = kpisList[0].sales;
    const lastS = kpisList[kpisList.length - 1].sales;
    if (firstS > 0) {
      salesTrend = round2(((lastS - firstS) / firstS) * 100);
    }
  }

  const monthlyTaxEstimates = ordered.map((m, idx) => {
    const k = kpisList[idx];
    if (k.totalTaxes > 0) return k.totalTaxes;
    const ivaRep = n0(m.iva_repercutido) > 0 ? n0(m.iva_repercutido) : k.sales * 0.1;
    const estDeductible = k.fbPurchases * 0.1;
    return Math.max(0, ivaRep - estDeductible);
  });
  const avgMonthlyTax = monthlyTaxEstimates.reduce((a, b) => a + b, 0) / count;
  const aeatWeekly = round2(avgMonthlyTax / 4.33);

  const leakVs60 =
    avgSales > 0 && primePct > 60 ? round2(avgSales * ((primePct - 60) / 100)) : 0;

  return {
    months_count: count,
    confirmed_count: ordered.filter((m) => m.status === 'CONFIRMED').length,
    total_sales_3m: round2(totalSales),
    avg_monthly_sales: avgSales,
    sales_trend_pct: salesTrend,
    food_cost_ratio: foodPct,
    labor_cost_ratio: laborPct,
    prime_cost_ratio: primePct,
    gross_margin_pct: grossMarginPct,
    break_even_monthly: beMonthly,
    break_even_daily: beDaily,
    aeat_weekly_reserve: aeatWeekly,
    monthly_leak_vs_60_pct: leakVs60,
  };
}

export function computeClientSoftWarnings(months: Partial<BaselineMonth>[]): BaselineWarning[] {
  const warnings: BaselineWarning[] = [];

  for (const row of months) {
    const periodKey =
      row.period_key ||
      (row.period_year && row.period_month
        ? `${row.period_year}-${String(row.period_month).padStart(2, '0')}`
        : '');
    const k = computeMonthKPIs(row);
    const ssCost = nOpt(row.labor_social_security);
    const ivaRep = nOpt(row.iva_repercutido);
    const rent = n0(row.fixed_rent_costs);
    const mod115 = n0(row.tax_mod_115);
    const waste = nOpt(row.estimated_waste);

    if (k.grossSalaries > 0 && ssCost !== null) {
      const ssRatio = (ssCost / k.grossSalaries) * 100;
      if (ssRatio < 26 || ssRatio > 38) {
        warnings.push({
          code: 'SS_RATIO_OUT_OF_RANGE',
          field: 'labor_social_security',
          period: periodKey,
          severity: 'warning',
          message: `SS empresa al ${ssRatio.toFixed(1)}% sobre brutos (habitual España: 26%–38%).`,
        });
      }
    }

    if (k.sales > 0 && ivaRep !== null && ivaRep > 0) {
      const ivaRatio = (ivaRep / k.sales) * 100;
      if (ivaRatio < 8 || ivaRatio > 12) {
        warnings.push({
          code: 'IVA_RATIO_OUT_OF_RANGE',
          field: 'iva_repercutido',
          period: periodKey,
          severity: 'warning',
          message: `IVA repercutido al ${ivaRatio.toFixed(1)}% sobre ventas netas (esperado 8%–12%).`,
        });
      }
    }

    if (k.sales > 0 && k.effectiveCogs > 0 && (k.foodCostRatio < 18 || k.foodCostRatio > 50)) {
      warnings.push({
        code: 'FOOD_COST_ANOMALY',
        field: 'fb_purchases',
        period: periodKey,
        severity: 'warning',
        message: `Food Cost en ${k.foodCostRatio.toFixed(1)}% (fuera de rango habitual 18%–50%).`,
      });
    }

    if (k.sales > 0 && k.primeCostRatio > 75) {
      warnings.push({
        code: 'PRIME_COST_HIGH',
        field: 'prime_cost_ratio',
        period: periodKey,
        severity: 'warning',
        message: `Prime Cost en ${k.primeCostRatio.toFixed(1)}% (>75%, nivel crítico).`,
      });
    }

    if (rent > 0 && mod115 > 0) {
      const modRatio = (mod115 / rent) * 100;
      if (modRatio < 18 || modRatio > 20) {
        warnings.push({
          code: 'MOD_115_RENT_MISMATCH',
          field: 'tax_mod_115',
          period: periodKey,
          severity: 'warning',
          message: `Modelo 115 equivale al ${modRatio.toFixed(1)}% del alquiler (retención estándar 19%).`,
        });
      }
    }

    if ((k.sales > 0 || k.fbPurchases > 0) && (waste === null || waste === 0)) {
      const est35 = round2(k.fbPurchases * 0.035);
      warnings.push({
        code: 'WASTE_ZERO_ESTIMATE',
        field: 'estimated_waste',
        period: periodKey,
        severity: 'info',
        message: `Sin merma declarada (0 €). Estándar oculto sectorial: ~${est35.toFixed(2)} €/mes.`,
      });
    }
  }

  return warnings;
}

export function diffMonthsCells(
  baseMonths: BaselineMonth[],
  previewMonths: BaselineMonth[]
): Record<string, Record<string, boolean>> {
  const diff: Record<string, Record<string, boolean>> = {};
  for (const prev of previewMonths) {
    const key = `${prev.period_year}-${String(prev.period_month).padStart(2, '0')}`;
    const orig = baseMonths.find(
      (b) => b.period_year === prev.period_year && b.period_month === prev.period_month
    );
    const changedFields: Record<string, boolean> = {};
    for (const def of BASELINE_ROW_DEFINITIONS) {
      const newVal = parseLocaleDecimal(prev[def.key] ?? null);
      const oldVal = orig ? parseLocaleDecimal(orig[def.key] ?? null) : null;
      if (newVal !== null && newVal !== oldVal) {
        changedFields[def.key] = true;
      }
    }
    diff[key] = changedFields;
  }
  return diff;
}
