import {
    AdvisorApiError,
    BillingApiError,
    FiscalConfigUpdateSchema,
    api as realApi,
    dispatchTrialExportLockedEvent,
    realAdvisorApi,
    type AdvisorBaselineLink,
    type AdvisorBaselineLinkCreateResponse,
    type AdvisorPortalSession,
    type AdvisorPortalSubmitPayload,
    type AdvisorPortalSubmitResponse,
    type Bank,
    type BankInstitution,
    type BankLinkSessionResponse,
    type BaselineMonth,
    type BaselineNudgeGenerated,
    type BaselinePayloadResponse,
    type BillingUsage,
    type CFOChatRequestPayload,
    type CFOChatResponse,
    type CheckoutCycle,
    type CheckoutSessionPayload,
    type CheckoutSessionResponse,
    type CompleteBankCallbackPayload,
    type CompleteBankCallbackResponse,
    type CreateBankLinkSessionPayload,
    type FiscalConfig,
    type FiscalConfigUpdatePayload,
    type ForceSyncBankResponse,
    type InvoiceUploadResponse,
    type QuickEstimatePayload,
    type SaveBaselinePayload,
} from './api';
import { scenarios, MOCK_OPERATIONS } from '@/mocks/mockData';
import { useAuthStore } from '@/stores/authStore';
import {
    computeClientSoftWarnings,
    computeMonthKPIs,
    computeSummaryFromMonths,
    getTargetThreeMonths,
} from '@/features/finance/baseline/baselineUtils';
import type { HistoricalOnboardingStatus } from '@/features/auth/types';
import type {
    EfficiencyImportResponse,
    EfficiencyOverview,
    HourlyEfficiencyMetric,
    StaffingConfig,
    StaffingConfigUpdatePayload,
    StaffRole,
    StaffShiftCrudResponse,
    StaffShiftItem,
    StaffShiftPayload,
} from '@/features/efficiency/types';
import type {
    InventoryItemOption,
    MenuEngineeringResponse,
    RecipeCreatePayload,
    RecipeDetailResponse,
    WasteLogCreatePayload,
    WasteLogItem,
} from '@/features/costs/types';

const USE_MOCKS = process.env.NEXT_PUBLIC_USE_MOCKS === 'true';
const SIMULATE_LATENCY = process.env.NEXT_PUBLIC_SIMULATE_LATENCY === 'true';
const MOCK_SCENARIO = process.env.NEXT_PUBLIC_MOCK_SCENARIO || 'default';

const delay = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));

let mockFiscalConfigState: FiscalConfig = {
    irpf_rate: 15.0,
    iva_rate: 21.0,
    monthly_social_security: 0.0,
    is_configured: false,
    updated_at: null,
};

let mockRestaurantData: Record<string, unknown> & {

    id: number;
    name: string;
    tax_id: string;
    subscription_plan: string;
    historical_onboarding_status: HistoricalOnboardingStatus;
} = {
    id: 1,
    name: "La Trastienda del Chef",
    tax_id: "B-12345678",
    subscription_plan: "PRO",
    historical_onboarding_status: "PENDING",
};

interface MockBaselineStoreState {
    historical_onboarding_status: HistoricalOnboardingStatus;
    historical_onboarding_updated_at: string | null;
    months: BaselineMonth[];
}

function createSkeletonMockMonths(): BaselineMonth[] {
    return getTargetThreeMonths().map((meta) => ({
        id: null,
        slot: meta.slot,
        period_year: meta.period_year,
        period_month: meta.period_month,
        period_key: meta.period_key,
        label: meta.label,
        short_label: meta.short_label,
        exists_in_db: false,
        data_trust_tier: 'SELF_DECLARED_BASELINE',
        is_fiscal_auditable: false,
        status: 'DRAFT',
        source: 'MANUAL_WEB',
        is_deleted: false,
        currency: 'EUR',
        opening_days: 26,
        confirmed_at: null,
        total_sales: null,
        sales_sala: null,
        sales_delivery: null,
        sales_other: null,
        iva_repercutido: null,
        fb_purchases: null,
        food_purchases: null,
        beverage_purchases: null,
        inventory_variation: null,
        estimated_waste: null,
        labor_gross_salaries: null,
        labor_kitchen_cost: null,
        labor_sala_cost: null,
        labor_management_cost: null,
        labor_social_security: null,
        labor_other_costs: null,
        fixed_rent_costs: null,
        electricity_cost: null,
        gas_water_cost: null,
        tpv_delivery_commissions: null,
        advisory_software_cost: null,
        insurance_maintenance_cost: null,
        other_fixed_costs: null,
        tax_obligations: null,
        tax_mod_303: null,
        tax_mod_111: null,
        tax_mod_115: null,
        tax_mod_130_202: null,
        loan_debt_payments: null,
        closing_bank_balance: null,
        total_labor_cost: '0.00',
        total_opex_cost: '0.00',
        total_taxes_cost: '0.00',
        effective_cogs: '0.00',
        food_cost_ratio: '0.00',
        labor_cost_ratio: '0.00',
        prime_cost_ratio: '0.00',
        gross_margin_pct: '0.00',
        break_even_monthly: '0.00',
        break_even_daily: '0.00',
        net_operating_estimate: '0.00',
    }));
}

let mockBaselineState: MockBaselineStoreState = {
    historical_onboarding_status: 'PENDING',
    historical_onboarding_updated_at: null,
    months: createSkeletonMockMonths(),
};

if (typeof window !== 'undefined') {
    const stored = localStorage.getItem('mockRestaurantData');
    if (stored) {
        mockRestaurantData = { ...mockRestaurantData, ...JSON.parse(stored) };
    }
    const storedBaseline = localStorage.getItem('mockBaselineState');
    if (storedBaseline) {
        try {
            mockBaselineState = JSON.parse(storedBaseline) as MockBaselineStoreState;
        } catch {
            // Ignorar si estaba corrupto
        }
    }
}

const persistMockBaseline = () => {
    if (typeof window !== 'undefined') {
        localStorage.setItem('mockBaselineState', JSON.stringify(mockBaselineState));
    }
};

const updateMockRestaurantData = (data: Record<string, unknown>) => {
    mockRestaurantData = { ...mockRestaurantData, ...data };
    if (typeof window !== 'undefined') {
        localStorage.setItem('mockRestaurantData', JSON.stringify(mockRestaurantData));
    }
    return mockRestaurantData;
};

function buildMockHydratedResponse(nudges_generated?: BaselineNudgeGenerated[]): BaselinePayloadResponse {
    const target_months = getTargetThreeMonths();
    const persisted = mockBaselineState.months.filter((m) => m.exists_in_db);
    const summary = computeSummaryFromMonths(persisted);
    const warnings = computeClientSoftWarnings(persisted);
    return {
        historical_onboarding_status: mockBaselineState.historical_onboarding_status,
        historical_onboarding_updated_at: mockBaselineState.historical_onboarding_updated_at,
        data_trust_tier: 'SELF_DECLARED_BASELINE',
        is_fiscal_auditable: false,
        target_months,
        months: mockBaselineState.months,
        summary,
        warnings,
        ...(nudges_generated ? { nudges_generated } : {}),
    };
}

function buildMockQuickEstimateMonths(avgSales: number, staffCount: number): BaselineMonth[] {
    const base = createSkeletonMockMonths();
    const iva = (avgSales * 0.1).toFixed(2);
    const fb = (avgSales * 0.3).toFixed(2);
    const waste = (avgSales * 0.3 * 0.035).toFixed(2);
    const gross = (staffCount * 1650).toFixed(2);
    const ss = (staffCount * 1650 * 0.31).toFixed(2);
    const rent = (avgSales * 0.1).toFixed(2);
    const elec = (avgSales * 0.035).toFixed(2);
    const gas = (avgSales * 0.015).toFixed(2);
    const other = (avgSales * 0.03).toFixed(2);

    return base.map((m) => {
        const next: BaselineMonth = {
            ...m,
            exists_in_db: true,
            status: 'DRAFT',
            source: 'QUICK_ESTIMATE',
            total_sales: avgSales.toFixed(2),
            iva_repercutido: iva,
            fb_purchases: fb,
            estimated_waste: waste,
            labor_gross_salaries: gross,
            labor_social_security: ss,
            fixed_rent_costs: rent,
            electricity_cost: elec,
            gas_water_cost: gas,
            other_fixed_costs: other,
        };
        const k = computeMonthKPIs(next);
        return {
            ...next,
            total_labor_cost: k.totalLabor.toFixed(2),
            total_opex_cost: k.totalOpex.toFixed(2),
            total_taxes_cost: k.totalTaxes.toFixed(2),
            effective_cogs: k.effectiveCogs.toFixed(2),
            food_cost_ratio: k.foodCostRatio.toFixed(2),
            labor_cost_ratio: k.laborCostRatio.toFixed(2),
            prime_cost_ratio: k.primeCostRatio.toFixed(2),
            gross_margin_pct: k.grossMarginPct.toFixed(2),
            break_even_monthly: k.breakEvenMonthly.toFixed(2),
            break_even_daily: k.breakEvenDaily.toFixed(2),
            net_operating_estimate: k.netOperatingEstimate.toFixed(2),
        };
    });
}

function buildMockNudges(months: BaselineMonth[]): BaselineNudgeGenerated[] {
    const summary = computeSummaryFromMonths(months);
    const nudges: BaselineNudgeGenerated[] = [];
    if (summary.prime_cost_ratio > 65) {
        nudges.push({
            id: 7001,
            type: 'PRIME_COST_HIGH',
            severity: summary.prime_cost_ratio > 72 ? 'CRITICAL' : 'HIGH',
            title: `Prime Cost en ${summary.prime_cost_ratio.toFixed(1)}% (objetivo < 60%)`,
            description: `Fuga estimada de ${summary.monthly_leak_vs_60_pct.toFixed(2)} €/mes frente al benchmark 60%.`,
            action_suggestion: 'Audita tus 5 compras F&B principales y cuadrantes de sala.',
        });
    }
    if (summary.aeat_weekly_reserve > 0) {
        nudges.push({
            id: 7003,
            type: 'AEAT_TAX_RESERVE',
            severity: 'MEDIUM',
            title: `Reserva semanal Hucha AEAT: ${summary.aeat_weekly_reserve.toFixed(2)} €/semana`,
            description: 'Reserva recomendada para evitar tensiones el día 20 del trimestre.',
            action_suggestion: 'Programa transferencia semanal automática a tu Hucha AEAT.',
        });
    }
    return nudges;
}

let mockEfficiencyConfig: StaffingConfig = {
    opening_time: '09:00',
    closing_time: '23:00',
    target_sales_per_staff_hour: 150,
    hourly_sales_estimates: {},
    updated_at: null,
};

let mockEfficiencyShifts: Array<{
    id: number;
    staff_label: string;
    role: StaffRole;
    hourly_cost: number;
    start_time: string;
    end_time: string;
    second_start_time: string | null;
    second_end_time: string | null;
    day_of_week: number | null;
    is_active: boolean;
}> = [];

const ROLE_DISPLAY_MAP: Record<StaffRole, string> = {
    COCINA: 'Cocina',
    SALA: 'Sala',
    BARRA: 'Barra',
    ENCARGADO: 'Encargado',
    DELIVERY: 'Delivery',
    OTROS: 'Otros',
};

function mockCoversHour(start: string | null, end: string | null, hour: number): boolean {
    if (!start || !end) return false;
    const [sh, sm] = start.split(':').map(Number);
    const [eh, em] = end.split(':').map(Number);
    const sMin = sh * 60 + sm;
    const eMin = eh * 60 + em;
    if (sMin === eMin) return false;
    const segs =
        eMin > sMin
            ? [[sMin, eMin]]
            : eMin > 0
              ? [[sMin, 1440], [0, eMin]]
              : [[sMin, 1440]];
    const slotStart = hour * 60;
    const slotEnd = (hour + 1) * 60;
    return segs.some(([a, b]) => a < slotEnd && b > slotStart);
}

function buildMockEfficiencyOverview(): EfficiencyOverview {
    const openH = Number(mockEfficiencyConfig.opening_time.split(':')[0] || 9);
    let closeH = Number(mockEfficiencyConfig.closing_time.split(':')[0] || 23);
    if (closeH <= openH) closeH += 24;
    const span = Math.min(24, Math.max(1, closeH - openH));
    const openHours = Array.from({ length: span }, (_, idx) => (openH + idx) % 24);
    const activeShifts = mockEfficiencyShifts.filter((s) => s.is_active);
    const salesValues = Object.values(mockEfficiencyConfig.hourly_sales_estimates || {});
    const salesSource = salesValues.some((v) => v > 0) ? 'manual_estimate' : 'none';
    const target = mockEfficiencyConfig.target_sales_per_staff_hour || 150;

    const hourly_metrics: HourlyEfficiencyMetric[] = openHours.map((h) => {
        const hourStr = `${String(h).padStart(2, '0')}:00`;
        const scheduled = activeShifts.filter(
            (s) => mockCoversHour(s.start_time, s.end_time, h) || mockCoversHour(s.second_start_time, s.second_end_time, h)
        ).length;
        const sales = Number(mockEfficiencyConfig.hourly_sales_estimates[hourStr] || 0);
        const efficiency = scheduled > 0 ? Number((sales / scheduled).toFixed(2)) : 0;
        const optimized = sales > 0 ? Math.max(1, Math.ceil(sales / target)) : 0;
        const status: HourlyEfficiencyMetric['status'] =
            scheduled > optimized ? 'overstaffed' : scheduled < optimized ? 'understaffed' : 'optimal';
        return {
            hour: hourStr,
            sales,
            staff_scheduled: scheduled,
            staff_optimized: optimized,
            efficiency,
            status,
        };
    });

    const totalSales = hourly_metrics.reduce((acc, m) => acc + m.sales, 0);
    const totalStaffHours = hourly_metrics.reduce((acc, m) => acc + m.staff_scheduled, 0);
    const totalDemandOrStaff = hourly_metrics.reduce((acc, m) => acc + Math.max(m.staff_scheduled, m.staff_optimized), 0);
    const diffSum = hourly_metrics.reduce((acc, m) => acc + Math.abs(m.staff_scheduled - m.staff_optimized), 0);

    const shifts: StaffShiftItem[] = activeShifts.map((s) => {
        const origHours = Number(
            (
                openHours.filter((h) => mockCoversHour(s.start_time, s.end_time, h)).length +
                openHours.filter((h) => mockCoversHour(s.second_start_time, s.second_end_time, h)).length
            ).toFixed(2)
        );
        const baseLabel = `${s.start_time} - ${s.end_time}`;
        const fullLabel =
            s.second_start_time && s.second_end_time
                ? `${baseLabel} / ${s.second_start_time} - ${s.second_end_time}`
                : baseLabel;
        return {
            ...s,
            role_display: ROLE_DISPLAY_MAP[s.role] || 'Otros',
            original_hours_label: fullLabel,
            original_hours: origHours,
            optimized_start: s.start_time,
            optimized_end: s.end_time,
            optimized_hours_label: fullLabel,
            optimized_hours: origHours,
            saving_eur: 0,
            status: 'kept',
        };
    });

    return {
        config: { ...mockEfficiencyConfig },
        sales_source: salesSource,
        kpis: {
            current_staff_count: activeShifts.length,
            active_shifts_count: activeShifts.length,
            scheduled_today_count: activeShifts.length,
            avg_sales_per_hour: totalStaffHours > 0 ? Number((totalSales / totalStaffHours).toFixed(2)) : 0,
            target_sales_per_hour: target,
            global_efficiency_pct:
                totalDemandOrStaff === 0
                    ? 0
                    : Math.max(0, Math.round(100 * (1 - diffSum / Math.max(1, totalDemandOrStaff)))),
            overstaffed_peak_hour: null,
            understaffed_peak_hour: null,
        },
        hourly_metrics,
        shifts,
    };
}

let mockBillingUsedCount = 12;

const buildMockBillingUsage = (): BillingUsage => {
    const limit = 500;
    const used = mockBillingUsedCount;
    const remaining = Math.max(0, limit - used);
    const ratio = used / limit;
    const percent = Math.round(Math.min(ratio, 1) * 10000) / 100;
    const isWarning = used >= Math.ceil(limit * 0.8);
    const isExhausted = used >= limit;
    const now = new Date();
    const nextMonth = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 1));
    return {
        plan: 'PRO',
        period: now.toISOString().slice(0, 7),
        used,
        limit,
        remaining,
        percent,
        ratio,
        warning_ratio: 0.8,
        is_exhausted: isExhausted,
        is_exceeded: isExhausted,
        is_warning: isWarning,
        enforcement: 'warn',
        resets_at: nextMonth.toISOString(),
        locals: { used: 1, limit: 1 },
        upgrade_offer: {
            target_plan: 'ENTERPRISE',
            cta_label: 'Hablar con ventas',
            cta_url: 'https://app.simbionte.net/pricing?intent=enterprise',
            reason: 'Gestionas más facturas de las que cubre tu plan.',
        },
    };
};

const triggerMockCsvDownload = (filename: string, csvContent: string): void => {
    const user = useAuthStore.getState().user;
    if (user?.subscription_status === 'ON_TRIAL') {
        const detail =
            'Las exportaciones y descargas están bloqueadas durante los 7 días de despliegue inicial.';
        dispatchTrialExportLockedEvent({
            code: 'trial_export_locked',
            detail,
            cta_label: 'Activar Plan Completo y Desbloquear Exportaciones Ahora',
            cta_url: '/pricing',
        });
        throw new BillingApiError(detail, 403, 'trial_export_locked');
    }

    if (typeof window !== 'undefined') {
        const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
        const url = window.URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        window.URL.revokeObjectURL(url);
    }
};

const mockApi: typeof realApi = {
    ...realApi,
    exportReconciledInvoicesCsv: async (): Promise<void> => {
        if (SIMULATE_LATENCY) await delay(250);
        const rows = MOCK_OPERATIONS.filter((op) => op.type === 'invoice').map((op) =>
            [op.id, op.date, op.title, op.description ?? '', op.amount ?? 0, op.status].join(',')
        );
        const csv = ['id,date,supplier,detail,total_amount,status', ...rows].join('\n');
        triggerMockCsvDownload(
            `simbionte_facturas_conciliadas_${new Date().toISOString().slice(0, 10)}.csv`,
            csv
        );
    },
    exportDashboardReportCsv: async (): Promise<void> => {
        if (SIMULATE_LATENCY) await delay(250);
        const scenario = scenarios[MOCK_SCENARIO as keyof typeof scenarios] || scenarios['default'];
        const dash = scenario.dashboard;
        const csv = [
            'section,key,value',
            `metric,gross_margin,${dash.gross_margin}`,
            `metric,food_cost,${dash.food_cost}`,
            `metric,weekly_savings,${dash.weekly_savings}`,
        ].join('\n');
        triggerMockCsvDownload(
            `simbionte_informe_ejecutivo_${new Date().toISOString().slice(0, 10)}.csv`,
            csv
        );
    },
    getBillingUsage: async (): Promise<BillingUsage> => {
        if (SIMULATE_LATENCY) await delay(200);
        return buildMockBillingUsage();
    },
    getCustomerPortalUrl: async () => {
        if (SIMULATE_LATENCY) await delay(800);
        return "https://app.lemonsqueezy.com/my-account/orders/mock-portal";
    },
    createCheckoutSession: async (payload: CheckoutSessionPayload): Promise<CheckoutSessionResponse> => {
        if (SIMULATE_LATENCY) await delay(400);
        const isTrialApplied = payload.cycle !== 'annual' && !payload.skip_trial;
        const variantKey =
            payload.cycle === 'annual'
                ? 'CFO_PRO_ANNUAL_DIRECT'
                : payload.cycle === 'semiannual'
                    ? (isTrialApplied ? 'CFO_PRO_SEMIANNUAL_TRIAL' : 'CFO_PRO_SEMIANNUAL_DIRECT')
                    : (isTrialApplied ? 'CFO_PRO_MONTHLY_TRIAL' : 'CFO_PRO_MONTHLY_DIRECT');
        return {
            checkout_url: `https://simbionte.lemonsqueezy.com/checkout/mock-${variantKey.toLowerCase()}`,
            variant_key: variantKey,
            trial_applied: isTrialApplied,
        };
    },
    getRestaurant: async () => {
        if (SIMULATE_LATENCY) await delay(300);
        return mockRestaurantData as never;
    },
    createRestaurant: async (data: unknown) => {
        if (SIMULATE_LATENCY) await delay(500);
        return updateMockRestaurantData({ ...(data as Record<string, unknown>), id: Date.now() }) as never;
    },
    updateRestaurant: async (id: number, data: unknown) => {
        if (SIMULATE_LATENCY) await delay(500);
        return updateMockRestaurantData(data as Record<string, unknown>) as never;
    },
    getDashboardMetrics: async () => {
        if (SIMULATE_LATENCY) await delay(800);
        if (mockBaselineState.historical_onboarding_status === 'COMPLETED') {
            const confirmed = mockBaselineState.months.filter((m) => m.status === 'CONFIRMED');
            const summary = computeSummaryFromMonths(confirmed);
            return {
                gross_margin: summary.gross_margin_pct,
                gross_margin_trend: 0,
                food_cost: summary.food_cost_ratio,
                food_cost_target: 30,
                food_cost_trend: 0,
                labor_cost: summary.labor_cost_ratio,
                prime_cost: summary.prime_cost_ratio,
                avg_monthly_sales: summary.avg_monthly_sales,
                break_even_daily: summary.break_even_daily,
                aeat_weekly_reserve: summary.aeat_weekly_reserve,
                weekly_savings: summary.monthly_leak_vs_60_pct > 0 ? Number((summary.monthly_leak_vs_60_pct / 4.33).toFixed(2)) : 0,
                data_source: 'manual_baseline',
                data_origin: 'SELF_DECLARED_BASELINE',
                historical_onboarding_status: 'COMPLETED',
                alerts: [],
            } as never;
        }
        if (mockBaselineState.historical_onboarding_status === 'SKIPPED') {
            return {
                gross_margin: 0,
                gross_margin_trend: 0,
                food_cost: 0,
                food_cost_target: 30,
                food_cost_trend: 0,
                labor_cost: 0,
                prime_cost: 0,
                avg_monthly_sales: 0,
                break_even_daily: 0,
                aeat_weekly_reserve: 0,
                weekly_savings: 0,
                data_source: 'none',
                data_origin: 'NONE',
                historical_onboarding_status: 'SKIPPED',
                alerts: [],
            } as never;
        }
        const scenario = scenarios[MOCK_SCENARIO as keyof typeof scenarios] || scenarios['default'];
        return {
            ...scenario.dashboard,
            data_source: 'verified_live',
            data_origin: 'VERIFIED',
            historical_onboarding_status: mockBaselineState.historical_onboarding_status,
        } as never;
    },
    getFinanceMetrics: async () => {
        if (SIMULATE_LATENCY) await delay(1000);
        const scenario = scenarios[MOCK_SCENARIO as keyof typeof scenarios] || scenarios['default'];
        return scenario.finance as never;
    },
    getFiscalConfig: async (): Promise<FiscalConfig> => {
        if (SIMULATE_LATENCY) await delay(250);
        return { ...mockFiscalConfigState };
    },
    updateFiscalConfig: async (payload: FiscalConfigUpdatePayload): Promise<FiscalConfig> => {
        const validated = FiscalConfigUpdateSchema.parse(payload);
        if (SIMULATE_LATENCY) await delay(250);
        mockFiscalConfigState = {
            ...validated,
            is_configured: true,
            updated_at: new Date().toISOString(),
        };
        return { ...mockFiscalConfigState };
    },
    getAlerts: async () => {
        if (SIMULATE_LATENCY) await delay(500);
        const scenario = scenarios[MOCK_SCENARIO as keyof typeof scenarios] || scenarios['default'];
        return scenario.dashboard.alerts as never;
    },
    uploadInvoice: async (file: File): Promise<InvoiceUploadResponse> => {
        if (SIMULATE_LATENCY) await delay(1500);
        mockBillingUsedCount += 1;
        const invoiceId = Date.now().toString();
        const invoiceData = {
            id: invoiceId,
            type: 'invoice',
            title: 'Factura Escaneada',
            description: `Archivo: ${file.name}`,
            amount: -Math.floor(Math.random() * 500) - 10,
            date: new Date().toISOString().slice(0, 10),
            status: 'COMPLETED',
            paymentStatus: 'PAID',
            extractedItems: [
                { name: 'Ítem extraído (IA)', quantity: 1, price: 100 }
            ]
        };
        MOCK_OPERATIONS.unshift(invoiceData as never);
        
        const scenario = scenarios[MOCK_SCENARIO as keyof typeof scenarios] || scenarios['default'];
        scenario.finance.current_balance += invoiceData.amount;
        
        return {
            invoice_id: invoiceId,
            status: 'PROCESSED',
            duplicate: false,
            message: 'Factura procesada con éxito (Mock).'
        };
    },
    getInvoiceStatus: async (invoiceId: string) => {
        if (SIMULATE_LATENCY) await delay(400);
        return {
            invoice_id: invoiceId,
            status: 'PROCESSED' as const,
            supplier: 'Proveedor Escaneado',
            total_amount: '125.50',
            date: new Date().toISOString().slice(0, 10),
            ocr_confidence_score: 95.0,
            ocr_provider: 'gemini-2.0-flash',
            line_items_count: 2
        };
    },
    getFinancialBaseline: async () => {
        if (SIMULATE_LATENCY) await delay(350);
        return buildMockHydratedResponse();
    },
    saveFinancialBaseline: async (payload: SaveBaselinePayload) => {
        if (SIMULATE_LATENCY) await delay(500);
        const nowIso = new Date().toISOString();
        if (payload.mode === 'QUICK_ESTIMATE') {
            mockBaselineState.months = buildMockQuickEstimateMonths(
                Number(payload.avg_monthly_sales || 25000),
                Number(payload.staff_count || 4)
            );
            persistMockBaseline();
            return buildMockHydratedResponse();
        }

        const isConfirm = payload.mode === 'CONFIRMED';
        const incoming = payload.months || [];
        mockBaselineState.months = mockBaselineState.months.map((existing) => {
            const match = incoming.find(
                (m) => m.period_year === existing.period_year && m.period_month === existing.period_month
            );
            if (!match) return existing;
            const merged: BaselineMonth = {
                ...existing,
                ...match,
                exists_in_db: true,
                status: isConfirm ? 'CONFIRMED' : existing.status === 'CONFIRMED' ? 'CONFIRMED' : 'DRAFT',
                confirmed_at: isConfirm ? existing.confirmed_at || nowIso : existing.confirmed_at,
            };
            const k = computeMonthKPIs(merged);
            return {
                ...merged,
                total_labor_cost: k.totalLabor.toFixed(2),
                total_opex_cost: k.totalOpex.toFixed(2),
                total_taxes_cost: k.totalTaxes.toFixed(2),
                effective_cogs: k.effectiveCogs.toFixed(2),
                food_cost_ratio: k.foodCostRatio.toFixed(2),
                labor_cost_ratio: k.laborCostRatio.toFixed(2),
                prime_cost_ratio: k.primeCostRatio.toFixed(2),
                gross_margin_pct: k.grossMarginPct.toFixed(2),
                break_even_monthly: k.breakEvenMonthly.toFixed(2),
                break_even_daily: k.breakEvenDaily.toFixed(2),
                net_operating_estimate: k.netOperatingEstimate.toFixed(2),
            };
        });

        let nudges: BaselineNudgeGenerated[] | undefined;
        if (isConfirm) {
            mockBaselineState.historical_onboarding_status = 'COMPLETED';
            mockBaselineState.historical_onboarding_updated_at = nowIso;
            updateMockRestaurantData({ historical_onboarding_status: 'COMPLETED' });
            nudges = buildMockNudges(mockBaselineState.months);
        }
        persistMockBaseline();
        return buildMockHydratedResponse(nudges);
    },
    skipBaselineOnboarding: async () => {
        if (SIMULATE_LATENCY) await delay(250);
        const nowIso = new Date().toISOString();
        if (mockBaselineState.historical_onboarding_status === 'PENDING') {
            mockBaselineState.historical_onboarding_status = 'SKIPPED';
            mockBaselineState.historical_onboarding_updated_at = nowIso;
            updateMockRestaurantData({ historical_onboarding_status: 'SKIPPED' });
            persistMockBaseline();
        }
        return {
            historical_onboarding_status: mockBaselineState.historical_onboarding_status,
            historical_onboarding_updated_at: mockBaselineState.historical_onboarding_updated_at,
        };
    },
    quickEstimateBaseline: async (payload: QuickEstimatePayload) => {
        if (SIMULATE_LATENCY) await delay(400);
        mockBaselineState.months = buildMockQuickEstimateMonths(
            Number(payload.avg_monthly_sales),
            Number(payload.staff_count)
        );
        persistMockBaseline();
        return buildMockHydratedResponse();
    },
    downloadBaselineTemplate: async () => {
        if (SIMULATE_LATENCY) await delay(300);
        if (typeof window !== 'undefined') {
            const blob = new Blob(['Simbionte Mock Template'], {
                type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            });
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = 'simbionte_historico_3_meses.xlsx';
            document.body.appendChild(a);
            a.click();
            a.remove();
            window.URL.revokeObjectURL(url);
        }
    },
    importBaselineExcel: async (file: File) => {
        if (SIMULATE_LATENCY) await delay(500);
        if (!file.name.toLowerCase().endsWith('.xlsx')) {
            throw new Error('Formato no permitido: solo se aceptan archivos .xlsx sin macros.');
        }
        const importedMonths = buildMockQuickEstimateMonths(29500, 4).map((m, idx) => ({
            ...m,
            source: 'EXCEL_IMPORT' as const,
            total_sales: (28000 + idx * 1500).toFixed(2),
            fb_purchases: (8400 + idx * 450).toFixed(2),
        }));
        return {
            file_sha256: 'a'.repeat(64),
            months: importedMonths,
            cell_errors: [],
            warnings: computeClientSoftWarnings(importedMonths),
            has_errors: false,
        };
    },
    recalculateBaseline: async () => {
        if (SIMULATE_LATENCY) await delay(400);
        const confirmed = mockBaselineState.months.filter((m) => m.status === 'CONFIRMED');
        const nudges = buildMockNudges(confirmed);
        return {
            status: 'recalculated',
            snapshot_id: 1,
            summary: computeSummaryFromMonths(confirmed),
            nudges_count: nudges.length,
            nudges: nudges.map((n) => ({ id: n.id, type: n.type, severity: n.severity, title: n.title })),
        };
    },
    listAdvisorBaselineLinks: async (): Promise<AdvisorBaselineLink[]> => {
        if (SIMULATE_LATENCY) await delay(200);
        return getMockAdvisorLinks().map(stripMockLinkToken);
    },
    createAdvisorBaselineLink: async (advisorLabel?: string): Promise<AdvisorBaselineLinkCreateResponse> => {
        if (SIMULATE_LATENCY) await delay(300);
        const now = new Date();
        const links = getMockAdvisorLinks();
        const recentCount = links.filter(
            (l) => now.getTime() - new Date(l.created_at).getTime() <= 24 * 60 * 60 * 1000
        ).length;
        if (recentCount >= 5) {
            throw new Error('Has alcanzado el máximo de 5 enlaces generados en las últimas 24 horas.');
        }

        const nowIso = now.toISOString();
        const updatedLinks: MockAdvisorLinkRecord[] = links.map((l) =>
            l.status === 'ACTIVE' ? { ...l, status: 'REVOKED', revoked_at: nowIso } : l
        );
        const token = `mock-adv-${Math.random().toString(36).slice(2, 12)}-${Date.now().toString(36)}`;
        const expiresAt = new Date(now.getTime() + 72 * 60 * 60 * 1000).toISOString();
        const newRecord: MockAdvisorLinkRecord = {
            id: typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
                ? crypto.randomUUID()
                : `adv-${Date.now()}`,
            advisor_label: (advisorLabel || '').trim(),
            status: 'ACTIVE',
            created_at: nowIso,
            expires_at: expiresAt,
            used_at: null,
            revoked_at: null,
            _mockToken: token,
        };
        updatedLinks.unshift(newRecord);
        saveMockAdvisorLinks(updatedLinks);

        const origin = typeof window !== 'undefined' ? window.location.origin : 'http://localhost:3000';
        return {
            ...stripMockLinkToken(newRecord),
            token,
            advisor_url: `${origin}/advisor/baseline/${token}`,
        };
    },
    revokeAdvisorBaselineLink: async (linkId: string): Promise<AdvisorBaselineLink> => {
        if (SIMULATE_LATENCY) await delay(200);
        const nowIso = new Date().toISOString();
        const links = getMockAdvisorLinks();
        let target: MockAdvisorLinkRecord | undefined;
        const updated = links.map((l) => {
            if (l.id !== linkId) return l;
            const next: MockAdvisorLinkRecord =
                l.status === 'ACTIVE' ? { ...l, status: 'REVOKED', revoked_at: nowIso } : l;
            target = next;
            return next;
        });
        if (!target) {
            throw new Error('Enlace de gestoría no encontrado.');
        }
        saveMockAdvisorLinks(updated);
        return stripMockLinkToken(target);
    },
    getEfficiencyOverview: async () => {
        if (SIMULATE_LATENCY) await delay(250);
        return buildMockEfficiencyOverview();
    },
    updateEfficiencyConfig: async (payload: StaffingConfigUpdatePayload) => {
        if (SIMULATE_LATENCY) await delay(250);
        mockEfficiencyConfig = {
            ...mockEfficiencyConfig,
            ...payload,
            updated_at: new Date().toISOString(),
        };
        return buildMockEfficiencyOverview();
    },
    createStaffShift: async (payload: StaffShiftPayload): Promise<StaffShiftCrudResponse> => {
        if (SIMULATE_LATENCY) await delay(250);
        const created = {
            id: Date.now(),
            staff_label: payload.staff_label,
            role: payload.role,
            hourly_cost: payload.hourly_cost,
            start_time: payload.start_time,
            end_time: payload.end_time,
            second_start_time: payload.second_start_time ?? null,
            second_end_time: payload.second_end_time ?? null,
            day_of_week: payload.day_of_week ?? null,
            is_active: payload.is_active ?? true,
        };
        mockEfficiencyShifts.push(created);
        return created;
    },
    updateStaffShift: async (id: number, payload: Partial<StaffShiftPayload>): Promise<StaffShiftCrudResponse> => {
        if (SIMULATE_LATENCY) await delay(250);
        let updated: StaffShiftCrudResponse | null = null;
        mockEfficiencyShifts = mockEfficiencyShifts.map((s) => {
            if (s.id !== id) return s;
            const next = { ...s, ...payload };
            updated = next;
            return next;
        });
        if (!updated) throw new Error('Turno no encontrado.');
        return updated;
    },
    deleteStaffShift: async (id: number) => {
        if (SIMULATE_LATENCY) await delay(200);
        mockEfficiencyShifts = mockEfficiencyShifts.filter((s) => s.id !== id);
        return { success: true };
    },
    importEfficiencySchedule: async (file: File, replaceExisting = false): Promise<EfficiencyImportResponse> => {
        if (SIMULATE_LATENCY) await delay(400);
        if (!file.name.match(/\.(csv|xlsx)$/i)) {
            throw new Error('Formato no permitido. Sube un archivo .csv o .xlsx.');
        }
        if (replaceExisting) {
            mockEfficiencyShifts = [];
        }
        const imported = {
            id: Date.now(),
            staff_label: file.name.replace(/\.(csv|xlsx)$/i, ''),
            role: 'SALA' as StaffRole,
            hourly_cost: 12,
            start_time: '12:00',
            end_time: '18:00',
            second_start_time: null,
            second_end_time: null,
            day_of_week: null,
            is_active: true,
        };
        mockEfficiencyShifts.push(imported);
        return {
            imported_count: 1,
            overview: buildMockEfficiencyOverview(),
        };
    },
    applyShiftOptimization: async (id: number, startTime?: string, endTime?: string) => {
        if (SIMULATE_LATENCY) await delay(250);
        if (startTime && endTime) {
            mockEfficiencyShifts = mockEfficiencyShifts.map((s) =>
                s.id === id ? { ...s, start_time: startTime, end_time: endTime } : s
            );
        }
        return buildMockEfficiencyOverview();
    },

    // --- Escandallos, Ingeniería de Menú y Mermas (/costs, solo si NEXT_PUBLIC_USE_MOCKS=true) ---
    getMenuEngineering: async (): Promise<MenuEngineeringResponse> => {
        if (SIMULATE_LATENCY) await delay(200);
        return {
            recipes: [],
            food_cost_metric: {
                id: 'food-cost',
                label: 'Food Cost Global',
                value: 0,
                target: 30,
                unit: '%',
                trend: 0,
                period: 'últimos 30 días',
                has_data: false,
            },
            waste_summary: {
                total_cost_eur: 0,
                total_quantity: 0,
                entries_count: 0,
                period_days: 30,
            },
            insight:
                'Modo demo sin escandallos cargados. Crea tu primer escandallo o sube una factura en el Escáner OCR.',
            inventory_count: 0,
            recipes_count: 0,
            invoices_count: 0,
        };
    },
    createRecipe: async (payload: RecipeCreatePayload): Promise<RecipeDetailResponse> => {
        if (SIMULATE_LATENCY) await delay(250);
        return {
            id: Date.now(),
            name: payload.name,
            category: payload.category,
            price: payload.sale_price,
            food_cost: 0,
            margin: payload.sale_price,
            food_cost_pct: 0,
            pos_product_name: payload.pos_product_name ?? '',
            is_active: payload.is_active ?? true,
            ingredients: [],
        };
    },
    deleteRecipe: async (_id: number) => {
        if (SIMULATE_LATENCY) await delay(150);
        return { success: true };
    },
    getWasteLogs: async (): Promise<WasteLogItem[]> => {
        if (SIMULATE_LATENCY) await delay(150);
        return [];
    },
    createWasteLog: async (payload: WasteLogCreatePayload): Promise<WasteLogItem> => {
        if (SIMULATE_LATENCY) await delay(200);
        const now = new Date().toISOString();
        return {
            id: Date.now(),
            inventory_item_id: payload.inventory_item_id,
            inventory_item_name: 'Materia prima demo',
            inventory_item_unit: 'kg',
            inventory_item_current_stock: 0,
            inventory_item_total_waste: payload.quantity,
            date: payload.date ?? now.slice(0, 10),
            quantity: payload.quantity,
            reason: payload.reason,
            reason_display: payload.reason,
            notes: payload.notes ?? '',
            estimated_cost: 0,
            created_at: now,
        };
    },
    getInventoryItems: async (): Promise<InventoryItemOption[]> => {
        if (SIMULATE_LATENCY) await delay(150);
        return [];
    },
    sendChatMessage: async (payload: CFOChatRequestPayload): Promise<CFOChatResponse> => {
        if (SIMULATE_LATENCY) await delay(450);
        return {
            message: `[DIAGNÓSTICO TÁCTICO]\nModo Mock Frontend activo (NEXT_PUBLIC_USE_MOCKS=true). Consulta recibida: "${payload.message.slice(0, 80)}".\n\n[DIRECTIVA INMEDIATA]\nDesactiva NEXT_PUBLIC_USE_MOCKS para conectar con el motor determinista de Django.`,
            citations: [],
            data_references: [],
            metadata: { mock_mode: true },
            action_type: null,
            requires_action: false,
            abstained: false,
            is_fiscal_auditable: false,
            grounding_violation: false,
            confidence: 0,
            nudges: [],
            provider_used: 'frontend_mock_gateway',
            tokens_used: 0,
            cached_tokens: 0,
            cost_eur: 0,
            latency_ms: 0,
            simulated: true,
        };
    },
    getSpanishInstitutions: async (country = 'ES'): Promise<BankInstitution[]> => {
        if (SIMULATE_LATENCY) await delay(250);
        const normalizedCountry = country.trim().toUpperCase() || 'ES';
        return MOCK_SPANISH_INSTITUTIONS.map((inst) => ({
            ...inst,
            country: normalizedCountry,
        }));
    },
    getBankingConnections: async (): Promise<Bank[]> => {
        if (SIMULATE_LATENCY) await delay(200);
        return [...mockBankConnections];
    },
    createBankLinkSession: async (
        _payload: CreateBankLinkSessionPayload = {}
    ): Promise<BankLinkSessionResponse> => {
        if (SIMULATE_LATENCY) await delay(300);
        return {
            provider: 'PLAID',
            link: undefined,
            link_url: undefined,
            link_token: 'mock-plaid-link-token',
        };
    },
    completeBankCallback: async (
        payload: CompleteBankCallbackPayload
    ): Promise<CompleteBankCallbackResponse> => {
        if (SIMULATE_LATENCY) await delay(300);
        const nowIso = new Date().toISOString();
        const newId = String(Date.now());
        mockBankConnections = [
            {
                id: newId,
                institution_id: payload.institution_id || 'ins_mock',
                institution_name: payload.institution_name || 'Banco Mock Plaid',
                provider: 'PLAID',
                status: 'LINKED',
                is_active: true,
                last_sync: nowIso,
                last_synced_at: nowIso,
                daily_sync_count: 0,
                created_at: nowIso,
            },
            ...mockBankConnections,
        ];
        return {
            provider: 'PLAID',
            status: 'LINKED',
            connection_id: Number(newId),
            message: 'Token público transformado y access_token cifrado exitosamente.',
            item_id: `item_${newId}`,
            success: true,
        };
    },
    forceSyncBank: async (connectionId: string): Promise<ForceSyncBankResponse> => {
        if (SIMULATE_LATENCY) await delay(300);
        const target = mockBankConnections.find((c) => c.id === connectionId);
        if (!target) {
            throw new Error('No hay una conexión válida.');
        }
        const nowIso = new Date().toISOString();
        mockBankConnections = mockBankConnections.map((c) =>
            c.id === connectionId ? { ...c, last_sync: nowIso, last_synced_at: nowIso } : c
        );
        return { message: 'Sincronización bancaria en progreso.' };
    },
    disconnectBank: async (connectionId: string) => {
        if (SIMULATE_LATENCY) await delay(250);
        mockBankConnections = mockBankConnections.filter((c) => c.id !== connectionId);
        return { success: true };
    },
    getManualZCloses: async () => [],
    createManualZClose: async (payload: import('./api').CreateManualZClosePayload) => {
        const cash = Number(payload.cash_amount || 0);
        const card = Number(payload.card_amount || 0);
        const transfer = Number(payload.transfer_amount || 0);
        const expenses = Number(payload.other_expenses || 0);
        const nowIso = new Date().toISOString();
        return {
            id: Date.now(),
            close_date: payload.close_date || nowIso.slice(0, 10),
            cash_amount: cash,
            card_amount: card,
            transfer_amount: transfer,
            other_expenses: expenses,
            total_sales: cash + card + transfer,
            notes: payload.notes || '',
            source: 'MANUAL',
            is_fiscal_auditable: false,
            created_at: nowIso,
        };
    },
    getManualBalances: async () => [],
    createManualBalance: async (payload: import('./api').CreateManualBalancePayload) => {
        const cash = Number(payload.cash_balance || 0);
        const bank = Number(payload.bank_balance || 0);
        const crypto = Number(payload.crypto_balance || 0);
        const nowIso = new Date().toISOString();
        return {
            id: Date.now(),
            recorded_at: nowIso,
            cash_balance: cash,
            bank_balance: bank,
            crypto_balance: crypto,
            total_balance: cash + bank + crypto,
            notes: payload.notes || '',
            source: 'MANUAL',
            is_fiscal_auditable: false,
            created_at: nowIso,
        };
    },
};

const MOCK_SPANISH_INSTITUTIONS: BankInstitution[] = [
    { id: 'CAIXABANK_CAIXESBB', name: 'CaixaBank', country: 'ES', logo_url: '', bic: 'CAIXESBBXXX' },
    { id: 'BBVA_BBVAESMM', name: 'BBVA', country: 'ES', logo_url: '', bic: 'BBVAESMMXXX' },
    { id: 'SANTANDER_ES_BSCHESMM', name: 'Banco Santander', country: 'ES', logo_url: '', bic: 'BSCHESMMXXX' },
    { id: 'SABADELL_BSABESBB', name: 'Banco Sabadell', country: 'ES', logo_url: '', bic: 'BSABESBBXXX' },
    { id: 'BANKINTER_BKBKESMM', name: 'Bankinter', country: 'ES', logo_url: '', bic: 'BKBKESMMXXX' },
    { id: 'RURALVIA_BCOEESMM', name: 'Ruralvía (Caja Rural)', country: 'ES', logo_url: '', bic: 'BCOEESMMXXX' },
    { id: 'CAJAMAR_CCRIES2A', name: 'Cajamar', country: 'ES', logo_url: '', bic: 'CCRIES2AXXX' },
    { id: 'KUTXABANK_BASKES2B', name: 'Kutxabank', country: 'ES', logo_url: '', bic: 'BASKES2BXXX' },
    { id: 'ABANCA_CAGLESMM', name: 'Abanca', country: 'ES', logo_url: '', bic: 'CAGLESMMXXX' },
];

let mockBankConnections: Bank[] = [];

interface MockAdvisorLinkRecord extends AdvisorBaselineLink {
    _mockToken: string;
}

const MOCK_ADVISOR_LINKS_KEY = 'simbionte_mock_advisor_links_v1';
let inMemoryMockAdvisorLinks: MockAdvisorLinkRecord[] = [];

function getMockAdvisorLinks(): MockAdvisorLinkRecord[] {
    if (typeof window !== 'undefined') {
        try {
            const raw = window.sessionStorage.getItem(MOCK_ADVISOR_LINKS_KEY);
            if (raw) {
                const parsed = JSON.parse(raw) as MockAdvisorLinkRecord[];
                if (Array.isArray(parsed)) {
                    inMemoryMockAdvisorLinks = parsed;
                }
            }
        } catch {
            // fallback in-memory
        }
    }
    const nowMs = Date.now();
    return inMemoryMockAdvisorLinks.map((l) =>
        l.status === 'ACTIVE' && new Date(l.expires_at).getTime() <= nowMs
            ? { ...l, status: 'EXPIRED' }
            : l
    );
}

function saveMockAdvisorLinks(links: MockAdvisorLinkRecord[]): void {
    inMemoryMockAdvisorLinks = links;
    if (typeof window !== 'undefined') {
        try {
            window.sessionStorage.setItem(MOCK_ADVISOR_LINKS_KEY, JSON.stringify(links));
        } catch {
            // ignore storage errors
        }
    }
}

function stripMockLinkToken(record: MockAdvisorLinkRecord): AdvisorBaselineLink {
    return {
        id: record.id,
        advisor_label: record.advisor_label,
        status: record.status,
        created_at: record.created_at,
        expires_at: record.expires_at,
        used_at: record.used_at ?? null,
        revoked_at: record.revoked_at ?? null,
    };
}

function findActiveMockAdvisorLink(token: string): MockAdvisorLinkRecord {
    const links = getMockAdvisorLinks();
    const match = links.find((l) => l._mockToken === token);
    if (!match || match.status !== 'ACTIVE' || new Date(match.expires_at).getTime() <= Date.now()) {
        throw new AdvisorApiError(
            'El enlace no es válido, ha expirado o ya ha sido utilizado.',
            410,
            'advisor_link_unavailable'
        );
    }
    return match;
}

export const mockAdvisorApi = {
    getSession: async (token: string): Promise<AdvisorPortalSession> => {
        if (SIMULATE_LATENCY) await delay(250);
        const link = findActiveMockAdvisorLink(token);
        return {
            restaurant_display_name: mockRestaurantData.name,
            advisor_label: link.advisor_label,
            expires_at: link.expires_at,
            currency: 'EUR',
            target_months: getTargetThreeMonths(),
            months: createSkeletonMockMonths(),
        };
    },
    downloadTemplate: async (token: string): Promise<void> => {
        if (SIMULATE_LATENCY) await delay(250);
        findActiveMockAdvisorLink(token);
        await mockApi.downloadBaselineTemplate();
    },
    importExcel: async (token: string, file: File) => {
        findActiveMockAdvisorLink(token);
        return mockApi.importBaselineExcel(file);
    },
    submitBaseline: async (
        token: string,
        payload: AdvisorPortalSubmitPayload
    ): Promise<AdvisorPortalSubmitResponse> => {
        if (SIMULATE_LATENCY) await delay(400);
        const link = findActiveMockAdvisorLink(token);
        const incoming = payload.months || [];
        const hasConfirmedConflict = incoming.some((m) =>
            mockBaselineState.months.some(
                (existing) =>
                    existing.period_year === m.period_year &&
                    existing.period_month === m.period_month &&
                    existing.status === 'CONFIRMED'
            )
        );
        if (hasConfirmedConflict) {
            throw new AdvisorApiError(
                'Ya existen meses confirmados por el propietario y no pueden sobrescribirse.',
                409,
                'confirmed_baseline_conflict'
            );
        }

        const nowIso = new Date().toISOString();
        const shouldAutoConfirm =
            mockBaselineState.historical_onboarding_status === 'PENDING' ||
            mockBaselineState.historical_onboarding_status === 'SKIPPED';

        mockBaselineState.months = mockBaselineState.months.map((existing) => {
            const match = incoming.find(
                (m) => m.period_year === existing.period_year && m.period_month === existing.period_month
            );
            if (!match) return existing;
            const merged: BaselineMonth = {
                ...existing,
                ...match,
                exists_in_db: true,
                source: 'ADVISOR_MAGIC_LINK',
                status: shouldAutoConfirm ? 'CONFIRMED' : 'DRAFT',
                confirmed_at: shouldAutoConfirm ? nowIso : existing.confirmed_at,
            };
            return merged;
        });

        if (shouldAutoConfirm) {
            mockBaselineState.historical_onboarding_status = 'COMPLETED';
            mockBaselineState.historical_onboarding_updated_at = nowIso;
            updateMockRestaurantData({ historical_onboarding_status: 'COMPLETED' });
        }
        persistMockBaseline();

        const updatedLinks = getMockAdvisorLinks().map((l) =>
            l.id === link.id ? { ...l, status: 'SUBMITTED' as const, used_at: nowIso } : l
        );
        saveMockAdvisorLinks(updatedLinks);

        return {
            status: 'submitted',
            submitted_at: nowIso,
        };
    },
};

export {
    BillingApiError,
    type BillingUsage,
    type CheckoutCycle,
    type CheckoutSessionPayload,
    type CheckoutSessionResponse,
    type InvoiceUploadResponse,
};
export const api = USE_MOCKS ? mockApi : realApi;
export const advisorApi = USE_MOCKS ? mockAdvisorApi : realAdvisorApi;


