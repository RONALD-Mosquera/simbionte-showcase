import { toast } from "sonner";
import { z } from "zod";
import type { POSConnection, POSConnectPayload } from '@/stores/posStore';
import type {
  EfficiencyImportResponse,
  EfficiencyOverview,
  StaffingConfigUpdatePayload,
  StaffShiftCrudResponse,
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
import { useAuthStore } from '@/stores/authStore';
import { isAuthOrCallbackPath } from '@/lib/authRouting';

export const BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
const API_URL = `${BASE_URL}/api/v1`;

let inFlightRefreshPromise: Promise<string | null> | null = null;

function getStoredTokens(): { accessToken: string | null; refreshToken: string | null } {
    const state = useAuthStore.getState();
    let accessToken = state.accessToken;
    let refreshToken = state.refreshToken;

    if (typeof window !== 'undefined' && (!accessToken || !refreshToken)) {
        try {
            const authStorage = sessionStorage.getItem('auth-storage');
            if (authStorage) {
                const parsed = JSON.parse(authStorage);
                accessToken = accessToken || parsed?.state?.accessToken || null;
                refreshToken = refreshToken || parsed?.state?.refreshToken || null;
            }
        } catch {
            // Error silencioso al leer storage
        }
    }

    return { accessToken, refreshToken };
}

function triggerUnauthorizedLogout(): void {
    try {
        useAuthStore.getState().logout();
    } catch {
        // Fallback seguro si el store aún no está listo
    }

    if (typeof window !== 'undefined') {
        try {
            sessionStorage.removeItem('auth-storage');
        } catch {
            // Ignorar error al limpiar storage
        }
        if (!isAuthOrCallbackPath(window.location.pathname)) {
            window.dispatchEvent(new CustomEvent('auth:unauthorized'));
        }
    }
}

function resolveRequestUrl(input: string): string {
    if (/^https?:\/\//i.test(input)) {
        return input;
    }
    if (input.startsWith('/api/')) {
        return `${BASE_URL}${input}`;
    }
    return `${API_URL}${input.startsWith('/') ? input : `/${input}`}`;
}

export async function refreshAccessToken(): Promise<string | null> {
    if (inFlightRefreshPromise) {
        return inFlightRefreshPromise;
    }

    inFlightRefreshPromise = (async (): Promise<string | null> => {
        const { refreshToken } = getStoredTokens();
        if (!refreshToken) {
            triggerUnauthorizedLogout();
            return null;
        }

        try {
            const response = await fetch(`${API_URL}/auth/token/refresh/`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ refresh: refreshToken }),
            });

            if (!response.ok) {
                triggerUnauthorizedLogout();
                return null;
            }

            const data = (await response.json().catch(() => null)) as {
                access?: string;
                refresh?: string;
            } | null;

            if (!data?.access) {
                triggerUnauthorizedLogout();
                return null;
            }

            useAuthStore.getState().updateTokens(data.access, data.refresh);
            return data.access;
        } catch {
            triggerUnauthorizedLogout();
            return null;
        } finally {
            inFlightRefreshPromise = null;
        }
    })();

    return inFlightRefreshPromise;
}

export interface AuthorizedFetchOptions {
    isFormData?: boolean;
    skipAuth?: boolean;
    tokenOverride?: string;
}

export async function authorizedFetch(
    input: string,
    init?: RequestInit,
    options?: AuthorizedFetchOptions
): Promise<Response> {
    const url = resolveRequestUrl(input);
    const isBodyFormData =
        Boolean(options?.isFormData) ||
        (typeof FormData !== 'undefined' && init?.body instanceof FormData);

    const { accessToken: storedToken } = getStoredTokens();
    const sentToken = options?.skipAuth ? null : (options?.tokenOverride || storedToken);

    const headers = new Headers(init?.headers);
    if (!isBodyFormData && !headers.has('Content-Type')) {
        headers.set('Content-Type', 'application/json');
    }
    if (sentToken && !headers.has('Authorization')) {
        headers.set('Authorization', `Bearer ${sentToken}`);
    }

    let response = await fetch(url, {
        ...init,
        headers,
    });

    if (response.status === 401 && !options?.skipAuth && sentToken) {
        const currentStoredToken = getStoredTokens().accessToken;
        const nextToken =
            !options?.tokenOverride && currentStoredToken && currentStoredToken !== sentToken
                ? currentStoredToken
                : await refreshAccessToken();

        if (!nextToken) {
            return response;
        }

        const retryHeaders = new Headers(init?.headers);
        if (!isBodyFormData && !retryHeaders.has('Content-Type')) {
            retryHeaders.set('Content-Type', 'application/json');
        }
        retryHeaders.set('Authorization', `Bearer ${nextToken}`);

        response = await fetch(url, {
            ...init,
            headers: retryHeaders,
        });

        if (response.status === 401) {
            triggerUnauthorizedLogout();
        }
    }

    return response;
}

interface FetchApiOptions extends RequestInit {
    skipAuth?: boolean;
    tokenOverride?: string;
}

const extractFirstNestedMessage = (val: unknown): string | undefined => {
    if (typeof val === 'string' && val.trim().length > 0) {
        return val.trim();
    }
    if (Array.isArray(val)) {
        for (const item of val) {
            const msg = extractFirstNestedMessage(item);
            if (msg) return msg;
        }
    } else if (val && typeof val === 'object') {
        for (const nestedVal of Object.values(val as Record<string, unknown>)) {
            const msg = extractFirstNestedMessage(nestedVal);
            if (msg) return msg;
        }
    }
    return undefined;
};

const extractApiErrorMessage = (err: unknown, fallback: string): string => {
    if (!err || typeof err !== 'object') return fallback;
    const record = err as Record<string, unknown>;

    for (const key of ['detail', 'error', 'message']) {
        const direct = record[key];
        if (typeof direct === 'string' && direct.trim().length > 0) {
            return direct.trim();
        }
    }

    const fromErrors = extractFirstNestedMessage(record.errors);
    if (fromErrors) return fromErrors;

    const fromNonField = extractFirstNestedMessage(record.non_field_errors);
    if (fromNonField) return fromNonField;

    for (const [key, val] of Object.entries(record)) {
        if (key === 'code' || key === 'status') continue;
        const msg = extractFirstNestedMessage(val);
        if (msg) return `${key}: ${msg}`;
    }

    return fallback;
};

const fetchApi = async <T>(
    endpoint: string,
    options?: FetchApiOptions,
    isFormData = false
): Promise<T> => {
    const { skipAuth, tokenOverride, ...requestInit } = options || {};
    try {
        const res = await authorizedFetch(`${API_URL}${endpoint}`, requestInit, {
            isFormData,
            skipAuth,
            tokenOverride,
        });

        if (!res.ok) {
            if (res.status === 401) {
                throw new Error("Sesión expirada o no autorizada");
            }
            if (res.status >= 500) {
                toast.error("Error de Comunicación con la Mente Central", {
                    description: "Sistemas temporalmente no disponibles.",
                });
            }
            const err: unknown = await res.json().catch(() => ({}));
            const fallbackMsg =
                res.status === 413
                    ? 'El fichero supera el tamaño máximo permitido (15 MB).'
                    : `Error en la llamada a ${endpoint}`;
            throw new Error(extractApiErrorMessage(err, fallbackMsg));
        }

        // Return null or boolean if response is 204 No Content
        if (res.status === 204) return true as unknown as T;

        return res.json() as Promise<T>;
    } catch (error: unknown) {
        if (error instanceof TypeError && error.message === 'Failed to fetch') {
            toast.error("Error de Comunicación con la Mente Central", {
                description: "Sistemas temporalmente no disponibles.",
            });
            throw new Error("Sistemas temporalmente no disponibles");
        }
        throw error;
    }
};

// --- SCHEMAS & INTERFACES (Strict Typing with Zod SSOT) ---
export const AuthResponseSchema = z.object({
    access: z.string(),
    refresh: z.string(),
});
export type AuthResponse = z.infer<typeof AuthResponseSchema>;

export const GenericSuccessSchema = z.object({
    success: z.boolean(),
});
export type GenericSuccess = z.infer<typeof GenericSuccessSchema>;

export const InvoiceLineItemSchema = z.object({
    id: z.number().optional(),
    product_name: z.string(),
    quantity: z.union([z.number(), z.string()]),
    unit: z.string().optional(),
    unit_price: z.union([z.number(), z.string()]),
    total_price: z.union([z.number(), z.string()]),
});
export type InvoiceLineItem = z.infer<typeof InvoiceLineItemSchema>;

export const InvoiceSchema = z.object({
    id: z.union([z.string(), z.number()]),
    supplier: z.string().nullable().optional(),
    supplier_name: z.string().optional(),
    supplier_tax_id: z.string().nullable().optional(),
    invoice_number: z.string().nullable().optional(),
    date: z.string().nullable().optional(),
    issue_date: z.string().optional(),
    due_date: z.string().nullable().optional(),
    total_amount: z.union([z.number(), z.string()]).nullable().optional(),
    status: z.string(),
    source: z.string().optional(),
    line_items: z.array(InvoiceLineItemSchema).optional(),
    ocr_confidence_score: z.number().nullable().optional(),
    created_at: z.string().optional(),
}).catchall(z.unknown());
export type Invoice = z.infer<typeof InvoiceSchema>;

export const AlertSchema = z.object({
    id: z.number(),
    severity: z.string(),
    type: z.string(),
    title: z.string(),
    description: z.string(),
    created_at: z.string(),
});
export type Alert = z.infer<typeof AlertSchema>;

export const DashboardMetricsSchema = z.object({
    gross_margin: z.number().nullable().optional(),
    gross_margin_trend: z.number().nullable().optional(),
    food_cost: z.number().nullable().optional(),
    food_cost_target: z.number().nullable().optional(),
    food_cost_trend: z.number().nullable().optional(),
    labor_cost: z.number().nullable().optional(),
    prime_cost: z.number().nullable().optional(),
    avg_monthly_sales: z.number().nullable().optional(),
    break_even_daily: z.number().nullable().optional(),
    aeat_weekly_reserve: z.number().nullable().optional(),
    weekly_savings: z.number().nullable().optional(),
    cash_balance: z.number().nullable().optional(),
    pos_sales_today: z.number().nullable().optional(),
    fiscal_health_score: z.number().nullable().optional(),
    data_source: z.enum(['verified_live', 'manual_baseline', 'none']).optional(),
    data_origin: z.enum(['VERIFIED', 'SELF_DECLARED_BASELINE', 'NONE']).optional(),
    historical_onboarding_status: z.enum(['PENDING', 'SKIPPED', 'COMPLETED']).optional(),
    recent_activity: z.array(z.unknown()).optional(),
    alerts: z.array(AlertSchema),
    is_bank_connected: z.boolean().optional(),
});
export type DashboardMetrics = z.infer<typeof DashboardMetricsSchema>;

export const GamificationBadgeSchema = z.object({
    id: z.union([z.string(), z.number()]),
    name: z.string(),
    description: z.string(),
    icon: z.string().optional(),
    unlocked: z.boolean(),
    category: z.string().optional(),
});
export type GamificationBadge = z.infer<typeof GamificationBadgeSchema>;

export const GamificationMetricsSchema = z.object({
    streak: z.object({
        current: z.number(),
        history: z.array(z.string()),
    }),
    badges: z.array(GamificationBadgeSchema),
});
export type GamificationMetrics = z.infer<typeof GamificationMetricsSchema>;

export const RestaurantSchema = z.object({
    id: z.number(),
    name: z.string(),
    tax_id: z.string().nullable().optional(),
    city: z.string().nullable().optional(),
    country: z.string().nullable().optional(),
    is_pro: z.boolean().optional(),
    subscription_plan: z.string().optional(),
    current_invoice_count: z.number().optional(),
    is_over_invoice_limit: z.boolean().optional(),
    historical_onboarding_status: z.enum(['PENDING', 'SKIPPED', 'COMPLETED']).optional(),
    created_at: z.string().optional(),
});
export type Restaurant = z.infer<typeof RestaurantSchema>;

const DecimalValueSchema = z.union([z.string(), z.number()]).nullable().optional();

export const BaselineTargetMonthSchema = z.object({
    slot: z.string(),
    period_year: z.number(),
    period_month: z.number(),
    period_key: z.string(),
    label: z.string(),
    short_label: z.string(),
});
export type BaselineTargetMonth = z.infer<typeof BaselineTargetMonthSchema>;

export const BaselineMonthSchema = z.object({
    id: z.union([z.string(), z.number()]).nullable().optional(),
    slot: z.string().optional(),
    period_year: z.number(),
    period_month: z.number(),
    period_key: z.string().optional(),
    label: z.string().optional(),
    short_label: z.string().optional(),
    exists_in_db: z.boolean().optional(),
    data_trust_tier: z.string().optional(),
    is_fiscal_auditable: z.boolean().optional(),
    status: z.enum(['DRAFT', 'CONFIRMED']).default('DRAFT'),
    source: z.enum(['MANUAL_WEB', 'EXCEL_IMPORT', 'QUICK_ESTIMATE', 'ADVISOR_MAGIC_LINK']).default('MANUAL_WEB'),
    is_deleted: z.boolean().optional(),
    currency: z.string().default('EUR'),
    opening_days: z.number().default(26),
    confirmed_at: z.string().nullable().optional(),
    // Bloque 1: Ingresos
    total_sales: DecimalValueSchema,
    sales_sala: DecimalValueSchema,
    sales_delivery: DecimalValueSchema,
    sales_other: DecimalValueSchema,
    iva_repercutido: DecimalValueSchema,
    // Bloque 2: COGS
    fb_purchases: DecimalValueSchema,
    food_purchases: DecimalValueSchema,
    beverage_purchases: DecimalValueSchema,
    inventory_variation: DecimalValueSchema,
    estimated_waste: DecimalValueSchema,
    // Bloque 3: Personal
    labor_gross_salaries: DecimalValueSchema,
    labor_kitchen_cost: DecimalValueSchema,
    labor_sala_cost: DecimalValueSchema,
    labor_management_cost: DecimalValueSchema,
    labor_social_security: DecimalValueSchema,
    labor_other_costs: DecimalValueSchema,
    // Bloque 4: OPEX
    fixed_rent_costs: DecimalValueSchema,
    electricity_cost: DecimalValueSchema,
    gas_water_cost: DecimalValueSchema,
    tpv_delivery_commissions: DecimalValueSchema,
    advisory_software_cost: DecimalValueSchema,
    insurance_maintenance_cost: DecimalValueSchema,
    other_fixed_costs: DecimalValueSchema,
    // Bloque 5: Impuestos AEAT
    tax_obligations: DecimalValueSchema,
    tax_mod_303: DecimalValueSchema,
    tax_mod_111: DecimalValueSchema,
    tax_mod_115: DecimalValueSchema,
    tax_mod_130_202: DecimalValueSchema,
    // Bloque 6: Tesorería
    loan_debt_payments: DecimalValueSchema,
    closing_bank_balance: DecimalValueSchema,
    // Propiedades calculadas
    total_labor_cost: DecimalValueSchema,
    total_opex_cost: DecimalValueSchema,
    total_taxes_cost: DecimalValueSchema,
    effective_cogs: DecimalValueSchema,
    food_cost_ratio: DecimalValueSchema,
    labor_cost_ratio: DecimalValueSchema,
    prime_cost_ratio: DecimalValueSchema,
    gross_margin_pct: DecimalValueSchema,
    break_even_monthly: DecimalValueSchema,
    break_even_daily: DecimalValueSchema,
    net_operating_estimate: DecimalValueSchema,
});
export type BaselineMonth = z.infer<typeof BaselineMonthSchema>;

export const BaselineSummarySchema = z.object({
    months_count: z.number(),
    confirmed_count: z.number(),
    total_sales_3m: z.number(),
    avg_monthly_sales: z.number(),
    sales_trend_pct: z.number(),
    food_cost_ratio: z.number(),
    labor_cost_ratio: z.number(),
    prime_cost_ratio: z.number(),
    gross_margin_pct: z.number(),
    break_even_monthly: z.number(),
    break_even_daily: z.number(),
    aeat_weekly_reserve: z.number(),
    monthly_leak_vs_60_pct: z.number(),
});
export type BaselineSummary = z.infer<typeof BaselineSummarySchema>;

export const BaselineWarningSchema = z.object({
    code: z.string(),
    field: z.string(),
    period: z.string(),
    severity: z.enum(['warning', 'info', 'error']).or(z.string()),
    message: z.string(),
});
export type BaselineWarning = z.infer<typeof BaselineWarningSchema>;

export const BaselineCellErrorSchema = z.object({
    cell: z.string(),
    field: z.string(),
    period: z.string(),
    message: z.string(),
});
export type BaselineCellError = z.infer<typeof BaselineCellErrorSchema>;

export const BaselineNudgeGeneratedSchema = z.object({
    id: z.number(),
    type: z.string(),
    severity: z.string(),
    title: z.string(),
    description: z.string(),
    action_suggestion: z.string().optional(),
});
export type BaselineNudgeGenerated = z.infer<typeof BaselineNudgeGeneratedSchema>;

export const BaselinePayloadResponseSchema = z.object({
    historical_onboarding_status: z.enum(['PENDING', 'SKIPPED', 'COMPLETED']),
    historical_onboarding_updated_at: z.string().nullable().optional(),
    data_trust_tier: z.string(),
    is_fiscal_auditable: z.boolean(),
    target_months: z.array(BaselineTargetMonthSchema),
    months: z.array(BaselineMonthSchema),
    summary: BaselineSummarySchema,
    warnings: z.array(BaselineWarningSchema),
    nudges_generated: z.array(BaselineNudgeGeneratedSchema).optional(),
});
export type BaselinePayloadResponse = z.infer<typeof BaselinePayloadResponseSchema>;

export const ExcelImportPreviewSchema = z.object({
    file_sha256: z.string(),
    months: z.array(BaselineMonthSchema),
    cell_errors: z.array(BaselineCellErrorSchema),
    warnings: z.array(BaselineWarningSchema),
    has_errors: z.boolean(),
});
export type ExcelImportPreview = z.infer<typeof ExcelImportPreviewSchema>;

export const BaselineSkipResponseSchema = z.object({
    historical_onboarding_status: z.enum(['PENDING', 'SKIPPED', 'COMPLETED']),
    historical_onboarding_updated_at: z.string().nullable().optional(),
});
export type BaselineSkipResponse = z.infer<typeof BaselineSkipResponseSchema>;

export const BaselineRecalculateResponseSchema = z.object({
    status: z.string(),
    snapshot_id: z.number().nullable().optional(),
    summary: BaselineSummarySchema,
    nudges_count: z.number(),
    nudges: z.array(
        z.object({
            id: z.number(),
            type: z.string(),
            severity: z.string(),
            title: z.string(),
        })
    ),
});
export type BaselineRecalculateResponse = z.infer<typeof BaselineRecalculateResponseSchema>;

export const AdvisorBaselineLinkStatusSchema = z.enum(['ACTIVE', 'SUBMITTED', 'REVOKED', 'EXPIRED']);
export type AdvisorBaselineLinkStatus = z.infer<typeof AdvisorBaselineLinkStatusSchema>;

export const AdvisorBaselineLinkSchema = z.object({
    id: z.string(),
    advisor_label: z.string(),
    status: AdvisorBaselineLinkStatusSchema,
    created_at: z.string(),
    expires_at: z.string(),
    used_at: z.string().nullable().optional(),
    revoked_at: z.string().nullable().optional(),
});
export type AdvisorBaselineLink = z.infer<typeof AdvisorBaselineLinkSchema>;

export const AdvisorBaselineLinkListResponseSchema = z.object({
    links: z.array(AdvisorBaselineLinkSchema),
});

export const AdvisorBaselineLinkCreateResponseSchema = AdvisorBaselineLinkSchema.extend({
    token: z.string(),
    advisor_url: z.string(),
});
export type AdvisorBaselineLinkCreateResponse = z.infer<typeof AdvisorBaselineLinkCreateResponseSchema>;

export const AdvisorPortalSessionSchema = z.object({
    restaurant_display_name: z.string(),
    advisor_label: z.string().optional().default(''),
    expires_at: z.string(),
    currency: z.string().default('EUR'),
    target_months: z.array(BaselineTargetMonthSchema),
    months: z.array(BaselineMonthSchema),
});
export type AdvisorPortalSession = z.infer<typeof AdvisorPortalSessionSchema>;

export const AdvisorPortalSubmitResponseSchema = z.object({
    status: z.string(),
    submitted_at: z.string(),
});
export type AdvisorPortalSubmitResponse = z.infer<typeof AdvisorPortalSubmitResponseSchema>;

export interface AdvisorPortalSubmitPayload {
    months: Array<Partial<BaselineMonth> & { period_year: number; period_month: number }>;
    file_sha256?: string;
}

export class AdvisorApiError extends Error {
    status: number;
    code?: string;

    constructor(message: string, status: number, code?: string) {
        super(message);
        this.name = 'AdvisorApiError';
        this.status = status;
        this.code = code;
    }
}

export interface SaveBaselinePayload {
    mode: 'DRAFT' | 'CONFIRMED' | 'QUICK_ESTIMATE';
    months?: Array<Partial<BaselineMonth> & { period_year: number; period_month: number }>;
    file_sha256?: string;
    avg_monthly_sales?: number | string;
    staff_count?: number;
}

export interface QuickEstimatePayload {
  avg_monthly_sales: number | string;
  staff_count: number;
}

const StaffRoleSchema = z.enum([
  'COCINA',
  'SALA',
  'BARRA',
  'ENCARGADO',
  'DELIVERY',
  'OTROS',
]);

export const StaffingConfigSchema = z.object({
  opening_time: z.string(),
  closing_time: z.string(),
  target_sales_per_staff_hour: z.number(),
  hourly_sales_estimates: z.record(z.string(), z.number()),
  updated_at: z.string().nullable().optional(),
});

export const StaffShiftItemSchema = z.object({
  id: z.number(),
  staff_label: z.string(),
  role: StaffRoleSchema,
  role_display: z.string(),
  hourly_cost: z.number().nullable(),
  start_time: z.string(),
  end_time: z.string(),
  second_start_time: z.string().nullable(),
  second_end_time: z.string().nullable(),
  day_of_week: z.number().nullable(),
  is_active: z.boolean(),
  original_hours_label: z.string(),
  original_hours: z.number(),
  optimized_start: z.string(),
  optimized_end: z.string(),
  optimized_hours_label: z.string(),
  optimized_hours: z.number(),
  saving_eur: z.number().nullable(),
  status: z.enum(['kept', 'optimized']),
});

export const StaffShiftCrudResponseSchema = z.object({
  id: z.number(),
  staff_label: z.string(),
  role: StaffRoleSchema,
  hourly_cost: z.union([z.number(), z.string()]),
  start_time: z.string(),
  end_time: z.string(),
  second_start_time: z.string().nullable(),
  second_end_time: z.string().nullable(),
  day_of_week: z.number().nullable(),
  is_active: z.boolean(),
  created_at: z.string().optional(),
  updated_at: z.string().optional(),
});

export const HourlyEfficiencyMetricSchema = z.object({
  hour: z.string(),
  sales: z.number(),
  staff_scheduled: z.number(),
  staff_optimized: z.number(),
  efficiency: z.number(),
  status: z.enum(['optimal', 'overstaffed', 'understaffed']),
});

export const EfficiencyKPIsSchema = z.object({
  current_staff_count: z.number(),
  active_shifts_count: z.number(),
  scheduled_today_count: z.number(),
  avg_sales_per_hour: z.number(),
  target_sales_per_hour: z.number(),
  global_efficiency_pct: z.number(),
  overstaffed_peak_hour: z.string().nullable(),
  understaffed_peak_hour: z.string().nullable(),
});

export const EfficiencyOverviewSchema = z.object({
  config: StaffingConfigSchema,
  sales_source: z.enum(['pos_live', 'manual_estimate', 'none']),
  kpis: EfficiencyKPIsSchema,
  hourly_metrics: z.array(HourlyEfficiencyMetricSchema),
  shifts: z.array(StaffShiftItemSchema),
});

export const EfficiencyImportResponseSchema = z.object({
  imported_count: z.number(),
  overview: EfficiencyOverviewSchema,
});

export const UserProfileSchema = z.object({
    id: z.number().optional(),
    email: z.string(),
    first_name: z.string(),
    last_name: z.string(),
    full_name: z.string().optional(),
    role: z.enum(['OWNER', 'STAFF', 'ADMIN_SIMBIONTE', 'SALES_REP']).or(z.string()).optional(),
    is_pro: z.boolean().optional(),
    is_staff: z.boolean().optional(),
    is_superuser: z.boolean().optional(),
    subscription_plan: z.string().optional(),
    subscription_status: z.enum(['FREE', 'ON_TRIAL', 'ACTIVE', 'PAST_DUE', 'CANCELLED', 'EXPIRED']).or(z.string()).optional(),
    trial_ends_at: z.string().nullable().optional(),
    subscription_renews_at: z.string().nullable().optional(),
    assigned_sales_rep_code: z.string().optional(),
    phone: z.string().nullable().optional(),
    access_source: z.string().optional(),
    date_joined: z.string().optional(),
    restaurant_id: z.number().nullable().optional(),
    restaurant: RestaurantSchema.nullable().optional(),
});
export type UserProfile = z.infer<typeof UserProfileSchema>;

export const BankingProviderSchema = z.enum(['GOCARDLESS', 'PLAID', 'NORMA43']);
export type BankingProvider = z.infer<typeof BankingProviderSchema>;

export const BankConnectionStatusSchema = z.enum([
    'PENDING',
    'LINKED',
    'ERROR',
    'EXPIRED',
    'DISCONNECTED',
    'pending',
    'linked',
    'error',
    'expired',
    'disconnected',
    'active',
]);

export const BankSchema = z.object({
    id: z.union([z.string(), z.number()]).transform((val) => String(val)),
    name: z.string().optional(),
    institution_name: z.string().optional(),
    institution_id: z.string().optional(),
    provider: BankingProviderSchema.or(z.string()).nullable().optional(),
    logo: z.string().nullable().optional(),
    logo_url: z.string().nullable().optional(),
    status: BankConnectionStatusSchema.or(z.string()).nullable().optional(),
    is_active: z.boolean().optional(),
    last_sync: z.string().nullable().optional(),
    last_synced_at: z.string().nullable().optional(),
    expires_at: z.string().nullable().optional(),
    daily_sync_count: z.number().nullable().optional(),
    created_at: z.string().nullable().optional(),
    connection_id: z.number().nullable().optional(),
}).transform((data) => ({
    ...data,
    last_sync: data.last_sync ?? data.last_synced_at ?? null,
    last_synced_at: data.last_synced_at ?? data.last_sync ?? null,
}));
export type Bank = z.infer<typeof BankSchema>;

export const FiscalConfigSchema = z.object({
    irpf_rate: z.coerce.number().finite().min(0).max(60),
    iva_rate: z.coerce.number().finite().min(0).max(30),
    monthly_social_security: z.coerce.number().finite().min(0).max(99999999.99),
    is_configured: z.boolean(),
    updated_at: z.string().nullable().optional(),
});
export type FiscalConfig = z.infer<typeof FiscalConfigSchema>;

export const FiscalConfigUpdateSchema = z.object({
    irpf_rate: z.number().finite().min(0).max(60),
    iva_rate: z.number().finite().min(0).max(30),
    monthly_social_security: z.number().finite().min(0).max(99999999.99),
});
export type FiscalConfigUpdatePayload = z.infer<typeof FiscalConfigUpdateSchema>;

export const FiscalPeriodProjectionSchema = z.object({
    total_deuda: z.number(),
    iva_cobrado: z.number(),
    iva_pagado: z.number(),
    iva_neto: z.number(),
    irpf: z.number(),
    seg_social: z.number(),
    ventas_netas: z.number(),
    gastos_deducibles: z.number(),
    has_data: z.boolean(),
    invoice_count: z.number(),
    pos_count: z.number(),
    labor_count: z.number(),
});
export type FiscalPeriodProjection = z.infer<typeof FiscalPeriodProjectionSchema>;

export const FiscalProjectionSchema = z.object({
    config: z.object({
        irpf_rate: z.coerce.number().finite().min(0).max(60),
        iva_rate: z.coerce.number().finite().min(0).max(30),
        monthly_social_security: z.coerce.number().finite().min(0).max(99999999.99),
        is_configured: z.boolean(),
    }),
    month: FiscalPeriodProjectionSchema,
    quarter: FiscalPeriodProjectionSchema,
});
export type FiscalProjection = z.infer<typeof FiscalProjectionSchema>;

export const CashFlowPointSchema = z.object({
    date: z.string(),
    balance: z.number(),
});
export type CashFlowPoint = z.infer<typeof CashFlowPointSchema>;

export const ActiveIntegrationSchema = z.object({
    id: z.union([z.string(), z.number()]),
    name: z.string(),
    logo: z.string().optional(),
    type: z.enum(['BANK', 'TPV']).optional(),
    status: z.string(),
    status_text: z.string().optional(),
    last_sync: z.string().nullable().optional(),
});

export const RiskyMovementSchema = z.object({
    id: z.union([z.string(), z.number()]).optional(),
    description: z.string(),
    severity: z.string().optional(),
    type: z.string().optional(),
    date: z.string().optional(),
    amount: z.number(),
});

export const FinanceMetricsSchema = z.object({
    active_integrations: z.array(ActiveIntegrationSchema),
    current_balance: z.number(),
    cashflow_history: z.array(CashFlowPointSchema),
    fiscal_health_score: z.number().nullable(),
    risky_movements: z.array(RiskyMovementSchema),
    has_bank_data: z.boolean().optional(),
    has_audit_data: z.boolean().optional(),
    fiscal_projection: FiscalProjectionSchema.optional(),
});
export type FinanceMetrics = z.infer<typeof FinanceMetricsSchema>;

export const BankTransactionSchema = z.object({
    id: z.number(),
    plaid_transaction_id: z.string(),
    date: z.string(),
    amount: z.union([z.number(), z.string()]),
    currency: z.string(),
    name: z.string(),
    merchant_name: z.string().nullable(),
    category: z.unknown().nullable(),
    pending: z.boolean(),
    created_at: z.string(),
});
export type BankTransaction = z.infer<typeof BankTransactionSchema>;

export const BankInstitutionSchema = z.object({
    id: z.string(),
    name: z.string(),
    country: z.string().default('ES'),
    logo_url: z.string().optional().default(''),
    logo: z.string().optional(),
    bic: z.string().optional().default(''),
});
export type BankInstitution = z.infer<typeof BankInstitutionSchema>;

export const CreateBankLinkSessionPayloadSchema = z.object({
    provider: z.enum(['PLAID']).optional(),
    institution_id: z.string().trim().min(1).max(128).optional(),
    redirect_url: z.string().url().optional(),
});
export type CreateBankLinkSessionPayload = z.infer<typeof CreateBankLinkSessionPayloadSchema>;

export const BankLinkSessionResponseSchema = z.object({
    provider: z.enum(['PLAID']).optional(),
    link: z.string().optional(),
    link_url: z.string().optional(),
    reference: z.string().nullable().optional(),
    expires_at: z.string().nullable().optional(),
    connection_id: z.union([z.number(), z.string()]).nullable().optional(),
    link_token: z.string().optional(),
    expiration: z.string().optional(),
    request_id: z.string().optional(),
}).transform((data) => {
    const resolvedLinkUrl = data.link_url ?? data.link;
    return {
        ...data,
        provider: 'PLAID' as const,
        link: resolvedLinkUrl,
        link_url: resolvedLinkUrl,
    };
});
export type BankLinkSessionResponse = z.infer<typeof BankLinkSessionResponseSchema>;

export const CompleteBankCallbackPayloadSchema = z.object({
    provider: z.enum(['PLAID']).optional(),
    public_token: z.string().trim().min(1),
    institution_id: z.string().optional(),
    institution_name: z.string().optional(),
});
export type CompleteBankCallbackPayload = z.infer<typeof CompleteBankCallbackPayloadSchema>;

export const CompleteBankCallbackResponseSchema = z.object({
    status: z.string().optional(),
    provider: z.string().optional(),
    message: z.string().optional(),
    connection_id: z.union([z.number(), z.string()]).optional(),
    account_ids: z.array(z.string()).optional(),
    accounts_count: z.number().optional(),
    item_id: z.string().optional(),
    success: z.boolean().optional(),
});
export type CompleteBankCallbackResponse = z.infer<typeof CompleteBankCallbackResponseSchema>;

export const ForceSyncBankResponseSchema = z.object({
    message: z.string().optional(),
    details: z.object({
        added: z.number().optional(),
    }).optional(),
}).catchall(z.unknown());
export type ForceSyncBankResponse = z.infer<typeof ForceSyncBankResponseSchema>;

export const LoginCredentialsSchema = z.object({
    email: z.string(),
    password: z.string().optional(),
}).catchall(z.unknown());
export type LoginCredentials = z.infer<typeof LoginCredentialsSchema>;

export const RegisterDataSchema = z.object({
    email: z.string(),
    first_name: z.string().optional(),
    password: z.string().optional(),
}).catchall(z.unknown());
export type RegisterData = z.infer<typeof RegisterDataSchema>;

export type OperationType = 'invoice' | 'balance' | 'z_report' | 'bank_sync' | 'pos_sync' | 'bank_transaction';
export type OperationStatus = 'COMPLETED' | 'PENDING' | 'ERROR';
export type PaymentStatus = 'PAID' | 'PENDING_PAYMENT' | 'OVERDUE' | 'N/A';

export interface LedgerItem {
  name: string;
  quantity: number;
  price: number;
}

export interface LedgerOperation {
  id: string;
  type: OperationType;
  title: string;
  description?: string;
  amount?: number;
  date: string;
  status: OperationStatus;
  paymentStatus: PaymentStatus;
  dueDate?: string;
  extractedItems?: LedgerItem[];
  aiWarnings?: string[];
}

export const InvoiceUploadResponseSchema = z.object({
  invoice_id: z.union([z.string(), z.number()]).transform(String).optional(),
  id: z.union([z.string(), z.number()]).transform(String).optional(),
  duplicate_of_id: z.union([z.string(), z.number()]).transform(String).optional(),
  task_id: z.string().nullable().optional(),
  status: z.string(),
  duplicate: z.boolean().optional(),
  existing_status: z.string().optional(),
  file_sha256: z.string().optional(),
  message: z.string().optional(),
}).catchall(z.unknown()).transform((data) => ({
  ...data,
  invoice_id: data.invoice_id ?? data.duplicate_of_id ?? data.id ?? '',
  duplicate: Boolean(data.duplicate || data.status === 'duplicate'),
}));

export type InvoiceUploadResponse = z.infer<typeof InvoiceUploadResponseSchema>;

export const BillingUsageSchema = z.object({
  plan: z.string(),
  period: z.string(),
  used: z.coerce.number().finite().nonnegative(),
  limit: z.coerce.number().finite().nonnegative().nullable(),
  remaining: z.coerce.number().finite().nonnegative().nullable(),
  percent: z.coerce.number().finite().nonnegative().optional(),
  ratio: z.coerce.number().finite().nonnegative().optional(),
  warning_ratio: z.coerce.number().finite().nonnegative().optional(),
  is_exhausted: z.boolean().optional(),
  is_exceeded: z.boolean().optional(),
  is_warning: z.boolean().default(false),
  enforcement: z.enum(['off', 'warn', 'enforce']).or(z.string()),
  resets_at: z.string(),
  locals: z.object({
    used: z.number(),
    limit: z.number().nullable(),
  }).optional(),
  upgrade_offer: z.object({
    target_plan: z.string(),
    cta_label: z.string(),
    cta_url: z.string(),
    reason: z.string(),
  }).optional(),
}).transform((data) => {
  const computedPercent =
    data.percent ??
    (data.limit && data.limit > 0
      ? Math.round(Math.min(data.used / data.limit, 1) * 10000) / 100
      : data.limit === 0
        ? 100
        : 0);
  const exhausted = Boolean(
    data.is_exhausted ??
    data.is_exceeded ??
    (data.limit !== null && data.used >= data.limit)
  );
  return {
    ...data,
    percent: computedPercent,
    ratio: data.ratio ?? (data.limit && data.limit > 0 ? data.used / data.limit : 0),
    warning_ratio: data.warning_ratio ?? 0.8,
    is_exhausted: exhausted,
    is_exceeded: exhausted,
  };
});

export type BillingUsage = z.infer<typeof BillingUsageSchema>;

export const CustomerPortalResponseSchema = z.object({
  url: z.string(),
});

export const CheckoutCycleSchema = z.enum(['monthly', 'semiannual', 'annual']);
export type CheckoutCycle = z.infer<typeof CheckoutCycleSchema>;

export interface CheckoutSessionPayload {
  cycle: CheckoutCycle;
  sales_rep_code?: string;
  skip_trial?: boolean;
}

export const CheckoutSessionResponseSchema = z.object({
  checkout_url: z.string(),
  variant_key: z.string(),
  trial_applied: z.boolean(),
});
export type CheckoutSessionResponse = z.infer<typeof CheckoutSessionResponseSchema>;

export class BillingApiError extends Error {
  status: number;
  code?: string;
  payload?: Record<string, unknown>;

  constructor(
    message: string,
    status: number,
    code?: string,
    payload?: Record<string, unknown>
  ) {
    super(message);
    this.name = 'BillingApiError';
    this.status = status;
    this.code = code;
    this.payload = payload;
  }
}

export function validateSafePortalUrl(rawUrl: string): string {
  const trimmed = rawUrl.trim();
  if (!trimmed || /[\u0000-\u001F\u007F]/.test(trimmed)) {
    throw new Error('La URL del portal de facturación contiene caracteres no válidos.');
  }
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new Error('La URL del portal de facturación no es válida.');
  }
  if (parsed.protocol !== 'https:' || !parsed.hostname || parsed.username || parsed.password) {
    throw new Error('La URL del portal de facturación no cumple los requisitos de seguridad HTTPS.');
  }
  const host = parsed.hostname.toLowerCase();
  if (host !== 'lemonsqueezy.com' && !host.endsWith('.lemonsqueezy.com')) {
    throw new Error('La URL del portal de facturación no pertenece a un dominio autorizado de Lemon Squeezy.');
  }
  return parsed.toString();
}

export interface InvoiceStatusResponse {
  invoice_id: string;
  status: 'PENDING_OCR' | 'PROCESSING' | 'PROCESSED' | 'ERROR';
  supplier?: string;
  invoice_number?: string;
  date?: string;
  total_amount?: string | number | null;
  tax_amount?: string | number | null;
  ocr_confidence_score?: number;
  ocr_provider?: string;
  line_items_count?: number;
  error?: string;
}

// --- Zod Schemas: Operativa Manual (Cierre Z & Saldo Manual) ---
export const ManualZCloseEntrySchema = z.object({
  id: z.number(),
  close_date: z.string(),
  cash_amount: DecimalValueSchema,
  card_amount: DecimalValueSchema,
  transfer_amount: DecimalValueSchema,
  other_expenses: DecimalValueSchema,
  total_sales: DecimalValueSchema,
  notes: z.string().optional().default(''),
  source: z.string(),
  is_fiscal_auditable: z.boolean(),
  created_at: z.string(),
});
export type ManualZCloseEntry = z.infer<typeof ManualZCloseEntrySchema>;

export interface CreateManualZClosePayload {
  close_date?: string;
  cash_amount: number;
  card_amount: number;
  transfer_amount: number;
  other_expenses?: number;
  notes?: string;
}

export const ManualCashBalanceEntrySchema = z.object({
  id: z.number(),
  recorded_at: z.string(),
  cash_balance: DecimalValueSchema,
  bank_balance: DecimalValueSchema,
  crypto_balance: DecimalValueSchema,
  total_balance: DecimalValueSchema,
  notes: z.string().optional().default(''),
  source: z.string(),
  is_fiscal_auditable: z.boolean(),
  created_at: z.string(),
});
export type ManualCashBalanceEntry = z.infer<typeof ManualCashBalanceEntrySchema>;

export interface CreateManualBalancePayload {
  cash_balance: number;
  bank_balance: number;
  crypto_balance?: number;
  notes?: string;
}

// --- Zod Schemas: Escandallos, Inventario y Mermas (/costs) ---
export const RecipeIngredientItemSchema = z.object({
  id: z.number(),
  inventory_item_id: z.number(),
  inventory_item_name: z.string(),
  gross_quantity: z.coerce.number().finite(),
  net_quantity: z.coerce.number().finite(),
  waste_pct: z.coerce.number().finite(),
  unit: z.string(),
  unit_cost: z.coerce.number().finite(),
  ingredient_cost: z.coerce.number().finite(),
});

export const MenuEngineeringRecipeSchema = z.object({
  id: z.number(),
  name: z.string(),
  category: z.string(),
  pos_product_name: z.string().default(''),
  is_active: z.boolean(),
  food_cost: z.coerce.number().finite(),
  price: z.coerce.number().finite(),
  margin: z.coerce.number().finite(),
  food_cost_pct: z.coerce.number().finite(),
  sales_volume: z.coerce.number().finite(),
  popularity: z.enum(['high', 'low']),
  profitability: z.enum(['high', 'low']),
  bcg_category: z.enum(['star', 'plowhorse', 'puzzle', 'dog']),
  ingredients: z.array(RecipeIngredientItemSchema),
});

export const FoodCostMetricApiSchema = z.object({
  id: z.string(),
  label: z.string(),
  value: z.coerce.number().finite(),
  target: z.coerce.number().finite(),
  unit: z.string(),
  trend: z.coerce.number().finite(),
  period: z.string(),
  has_data: z.boolean(),
});

export const WasteSummarySchema = z.object({
  total_cost_eur: z.coerce.number().finite(),
  total_quantity: z.coerce.number().finite(),
  entries_count: z.number(),
  period_days: z.number(),
});

export const MenuEngineeringResponseSchema = z.object({
  recipes: z.array(MenuEngineeringRecipeSchema),
  food_cost_metric: FoodCostMetricApiSchema,
  waste_summary: WasteSummarySchema,
  insight: z.string(),
  inventory_count: z.number(),
  recipes_count: z.number(),
  invoices_count: z.number(),
});

export const RecipeDetailResponseSchema = z.object({
  id: z.number(),
  name: z.string(),
  category: z.string(),
  price: z.coerce.number().finite(),
  food_cost: z.coerce.number().finite(),
  margin: z.coerce.number().finite(),
  food_cost_pct: z.coerce.number().finite(),
  pos_product_name: z.string().default(''),
  is_active: z.boolean(),
  ingredients: z.array(RecipeIngredientItemSchema),
  created_at: z.string().optional(),
  updated_at: z.string().optional(),
});

export const WasteLogItemSchema = z.object({
  id: z.number(),
  inventory_item_id: z.number(),
  inventory_item_name: z.string(),
  inventory_item_unit: z.string(),
  inventory_item_current_stock: z.coerce.number().finite(),
  inventory_item_total_waste: z.coerce.number().finite(),
  date: z.string(),
  quantity: z.coerce.number().finite(),
  reason: z.enum(['SPOILAGE', 'PREP_ERROR', 'OVERPRODUCTION', 'DAMAGED', 'OTHER']),
  reason_display: z.string(),
  notes: z.string().default(''),
  estimated_cost: z.coerce.number().finite(),
  created_at: z.string(),
});

export class ChatApiError extends Error {
    status: number;
    code?: string;

    constructor(message: string, status: number, code?: string) {
        super(message);
        this.name = 'ChatApiError';
        this.status = status;
        this.code = code;
    }
}

export const CFOChatHistoryTurnSchema = z.object({
    role: z.enum(['user', 'assistant']),
    content: z.string().trim().min(1).max(1500),
});
export type CFOChatHistoryTurn = z.infer<typeof CFOChatHistoryTurnSchema>;

export const CFOChatRequestSchema = z.object({
    message: z.string().trim().min(1).max(1000),
    history: z.array(CFOChatHistoryTurnSchema).max(6).optional(),
});
export type CFOChatRequestPayload = z.infer<typeof CFOChatRequestSchema>;

export const CFOChatCitationSchema = z.union([
    z.string(),
    z.record(z.string(), z.unknown()),
]);
export type CFOChatCitation = z.infer<typeof CFOChatCitationSchema>;

export const SAFE_INTERNAL_ROUTE_RE = /^\/(?!\/|\\)[^\s]*$/;

export function isSafeInternalRoute(route: unknown): route is string {
    return (
        typeof route === 'string' &&
        SAFE_INTERNAL_ROUTE_RE.test(route) &&
        !route.includes('://')
    );
}

export const CFOChatMissingDataCtaSchema = z.object({
    label: z.string(),
    route: z
        .string()
        .regex(SAFE_INTERNAL_ROUTE_RE, 'Ruta interna no válida')
        .refine((val) => !val.includes('://'), 'Protocolo externo no permitido'),
});
export type CFOChatMissingDataCta = z.infer<typeof CFOChatMissingDataCtaSchema>;

export const CFOChatResponseSchema = z.object({
    message: z.string(),
    citations: z.array(CFOChatCitationSchema).default([]),
    data_references: z.array(CFOChatCitationSchema).default([]),
    metadata: z.record(z.string(), z.unknown()).default({}),
    action_type: z.string().nullable().optional(),
    requires_action: z.boolean().optional().default(false),
    abstained: z.boolean(),
    is_fiscal_auditable: z.boolean(),
    grounding_violation: z.boolean(),
    confidence: z.coerce.number().finite().default(0),
    nudges: z.array(z.string()).optional().default([]),
    provider_used: z.string(),
    tokens_used: z.coerce.number().finite().default(0),
    cached_tokens: z.coerce.number().finite().optional().default(0),
    cost_eur: z.coerce.number().finite().optional().default(0),
    latency_ms: z.coerce.number().finite().default(0),
    simulated: z.boolean(),
});
export type CFOChatResponse = z.infer<typeof CFOChatResponseSchema>;

export const InventoryItemOptionSchema = z.object({
  id: z.number(),
  name: z.string(),
  sku: z.string().nullable().optional(),
  category: z.string(),
  unit: z.string(),
  current_stock: z.coerce.number().finite(),
  min_stock_alert: z.coerce.number().finite(),
  standard_cost: z.coerce.number().finite().nullable(),
  total_waste: z.coerce.number().finite(),
});

// --- API CLIENT ---
export const TRIAL_EXPORT_LOCKED_EVENT = 'simbionte:trial-export-locked';

export interface TrialExportLockedDetail {
  code?: string;
  detail?: string;
  cta_label?: string;
  cta_url?: string;
}

export function dispatchTrialExportLockedEvent(detail?: TrialExportLockedDetail): void {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent<TrialExportLockedDetail>(TRIAL_EXPORT_LOCKED_EVENT, { detail }));
  }
}

async function downloadCsvExport(endpoint: string, defaultFilename: string): Promise<void> {
  let res: Response;
  try {
    res = await authorizedFetch(`${API_URL}${endpoint}`, {
      method: 'GET',
      headers: { Accept: 'text/csv, application/json' },
    });
  } catch (error: unknown) {
    if (error instanceof TypeError && error.message === 'Failed to fetch') {
      throw new BillingApiError('Sistemas temporalmente no disponibles', 0, 'network_error');
    }
    throw error;
  }

  if (!res.ok) {
    if (res.status === 401) {
      throw new BillingApiError('Sesión expirada o no autorizada', 401, 'unauthorized');
    }
    const errBody = (await res.json().catch(() => ({}))) as Record<string, unknown>;
    const code = typeof errBody.code === 'string' ? errBody.code : undefined;

    if (res.status === 403 && code === 'trial_export_locked') {
      dispatchTrialExportLockedEvent({
        code: 'trial_export_locked',
        detail:
          typeof errBody.detail === 'string'
            ? errBody.detail
            : 'Las exportaciones están bloqueadas durante los 7 días de despliegue inicial.',
        cta_label: typeof errBody.cta_label === 'string' ? errBody.cta_label : undefined,
        cta_url: typeof errBody.cta_url === 'string' ? errBody.cta_url : undefined,
      });
    }

    throw new BillingApiError(
      extractApiErrorMessage(errBody, 'No se pudo exportar el archivo CSV.'),
      res.status,
      code,
      errBody
    );
  }

  const blob = await res.blob();
  if (typeof window !== 'undefined') {
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = defaultFilename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.URL.revokeObjectURL(url);
  }
}

export const api = {
  uploadInvoice: async (file: File): Promise<InvoiceUploadResponse> => {
      const formData = new FormData();
      formData.append('file', file);
      let res: Response;
      try {
          res = await authorizedFetch(`${API_URL}/finance/invoices/upload/`, {
              method: 'POST',
              body: formData,
          }, { isFormData: true });
      } catch (error: unknown) {
          if (error instanceof TypeError && error.message === 'Failed to fetch') {
              toast.error("Error de Comunicación con la Mente Central", {
                  description: "Sistemas temporalmente no disponibles.",
              });
              throw new Error("Sistemas temporalmente no disponibles");
          }
          throw error;
      }

      if (!res.ok) {
          if (res.status === 401) {
              throw new BillingApiError('Sesión expirada o no autorizada', 401, 'unauthorized');
          }
          if (res.status >= 500) {
              toast.error("Error de Comunicación con la Mente Central", {
                  description: "Sistemas temporalmente no disponibles.",
              });
          }
          const errBody = (await res.json().catch(() => ({}))) as Record<string, unknown>;
          const code = typeof errBody.code === 'string' ? errBody.code : undefined;
          const fallbackMsg =
              res.status === 402
                  ? 'Has alcanzado el límite mensual de documentos OCR de tu plan.'
                  : res.status === 413
                    ? 'El fichero supera el tamaño máximo permitido (15 MB).'
                    : 'Error en la subida de la factura.';
          throw new BillingApiError(
              extractApiErrorMessage(errBody, fallbackMsg),
              res.status,
              code ?? (res.status === 402 ? 'fair_use_exceeded' : undefined),
              errBody
          );
      }

      const data: unknown = await res.json();
      return InvoiceUploadResponseSchema.parse(data);
  },

  getInvoiceStatus: (invoiceId: string): Promise<InvoiceStatusResponse> =>
      fetchApi<InvoiceStatusResponse>(`/finance/invoices/${encodeURIComponent(invoiceId)}/status/`),

  getInvoices: (): Promise<Invoice[]> => fetchApi<Invoice[]>('/finance/invoices/'),
  updateInvoice: async (
    invoiceId: string,
    payload: { due_date?: string | null }
  ): Promise<Invoice> => {
    const res = await authorizedFetch(`${API_URL}/finance/invoices/${encodeURIComponent(invoiceId)}/`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      if (res.status === 401) {
        throw new BillingApiError('Sesión expirada o no autorizada', 401, 'unauthorized');
      }
      const errBody = (await res.json().catch(() => ({}))) as Record<string, unknown>;
      const code = typeof errBody.code === 'string' ? errBody.code : undefined;
      throw new BillingApiError(
        extractApiErrorMessage(errBody, 'No se pudo actualizar la factura.'),
        res.status,
        code,
        errBody
      );
    }
    return res.json() as Promise<Invoice>;
  },
  deleteInvoice: (id: string | number): Promise<GenericSuccess> => fetchApi<GenericSuccess>(`/finance/invoices/${id}/`, { method: 'DELETE' }),
  exportReconciledInvoicesCsv: (): Promise<void> =>
    downloadCsvExport(
      '/finance/invoices/export/?format=csv',
      `simbionte_facturas_conciliadas_${new Date().toISOString().slice(0, 10)}.csv`
    ),
  exportDashboardReportCsv: (): Promise<void> =>
    downloadCsvExport(
      '/dashboard/export-report/?format=csv',
      `simbionte_informe_ejecutivo_${new Date().toISOString().slice(0, 10)}.csv`
    ),
  
  getDashboardMetrics: async (): Promise<DashboardMetrics> => {
    const res = await fetchApi<unknown>('/dashboard/dashboard/');
    return DashboardMetricsSchema.parse(res);
  },
  
  login: (credentials: LoginCredentials): Promise<AuthResponse> =>
    fetchApi<AuthResponse>('/auth/login/', { method: 'POST', body: JSON.stringify(credentials), skipAuth: true }),
  register: (data: RegisterData): Promise<GenericSuccess> =>
    fetchApi<GenericSuccess>('/auth/register/', { method: 'POST', body: JSON.stringify(data), skipAuth: true }),
  
  getAlerts: (): Promise<Alert[]> =>
    fetchApi<Alert[]>('/dashboard/alerts/'),
  dismissAlert: (id: number): Promise<GenericSuccess> => fetchApi<GenericSuccess>(`/dashboard/alerts/${id}/dismiss/`, { method: 'POST' }),
  
  getGamificationMetrics: async (): Promise<GamificationMetrics> => {
    const res = await fetchApi<unknown>('/dashboard/gamification/');
    return GamificationMetricsSchema.parse(res);
  },
  
  getBillingUsage: async (): Promise<BillingUsage> => {
      const res = await fetchApi<unknown>('/finance/billing/usage/');
      return BillingUsageSchema.parse(res);
  },

  getCustomerPortalUrl: async (): Promise<string> => {
      let res: Response;
      try {
          res = await authorizedFetch(`${API_URL}/finance/billing/customer-portal/`, {
              method: 'POST',
          });
      } catch (error: unknown) {
          if (error instanceof TypeError && error.message === 'Failed to fetch') {
              throw new BillingApiError('Sistemas temporalmente no disponibles', 0, 'network_error');
          }
          throw error;
      }

      if (!res.ok) {
          if (res.status === 401) {
              throw new BillingApiError('Sesión expirada o no autorizada', 401, 'unauthorized');
          }
          const errBody = (await res.json().catch(() => ({}))) as Record<string, unknown>;
          const code = typeof errBody.code === 'string' ? errBody.code : undefined;
          throw new BillingApiError(
              extractApiErrorMessage(errBody, 'No se pudo acceder al portal de facturación.'),
              res.status,
              code,
              errBody
          );
      }

      const data: unknown = await res.json();
      const parsed = CustomerPortalResponseSchema.parse(data);
      return validateSafePortalUrl(parsed.url);
  },
  createCheckoutSession: async (
      payload: CheckoutSessionPayload
  ): Promise<CheckoutSessionResponse> => {
      const validatedPayload = {
          cycle: CheckoutCycleSchema.parse(payload.cycle),
          ...(payload.sales_rep_code ? { sales_rep_code: payload.sales_rep_code } : {}),
          ...(payload.skip_trial !== undefined ? { skip_trial: Boolean(payload.skip_trial) } : {}),
      };
      let res: Response;
      try {
          res = await authorizedFetch(`${API_URL}/finance/billing/checkout-session/`, {
              method: 'POST',
              body: JSON.stringify(validatedPayload),
          });
      } catch (error: unknown) {
          if (error instanceof TypeError && error.message === 'Failed to fetch') {
              throw new BillingApiError('Sistemas temporalmente no disponibles', 0, 'network_error');
          }
          throw error;
      }

      if (!res.ok) {
          if (res.status === 401) {
              throw new BillingApiError('Sesión expirada o no autorizada', 401, 'unauthorized');
          }
          const errBody = (await res.json().catch(() => ({}))) as Record<string, unknown>;
          const code = typeof errBody.code === 'string' ? errBody.code : undefined;
          throw new BillingApiError(
              extractApiErrorMessage(errBody, 'No se pudo iniciar el proceso de pago.'),
              res.status,
              code,
              errBody
          );
      }

      const data: unknown = await res.json();
      const parsed = CheckoutSessionResponseSchema.parse(data);
      return {
          ...parsed,
          checkout_url: validateSafePortalUrl(parsed.checkout_url),
      };
  },
  
  getRestaurant: async (): Promise<Restaurant | null> => {
    const res = await fetchApi<Restaurant | Restaurant[]>('/auth/restaurant/');
    if (Array.isArray(res)) return res[0] ?? null;
    return res;
  },
  createRestaurant: (data: Partial<Restaurant>): Promise<Restaurant> => fetchApi<Restaurant>(`/auth/restaurant/`, { method: 'POST', body: JSON.stringify(data) }),
  updateRestaurant: (id: number, data: Partial<Restaurant>): Promise<Restaurant> => fetchApi<Restaurant>(`/auth/restaurant/${id}/`, { method: 'PATCH', body: JSON.stringify(data) }),
  
  getProfile: (): Promise<UserProfile> => fetchApi<UserProfile>('/auth/me/'),
  updateProfile: (data: Partial<UserProfile>): Promise<UserProfile> => fetchApi<UserProfile>('/auth/profile/', { method: 'PATCH', body: JSON.stringify(data) }),
  changePassword: (data: Record<string, string>): Promise<GenericSuccess> => fetchApi<GenericSuccess>('/auth/change-password/', { method: 'POST', body: JSON.stringify(data) }),
  
  getBankingConnections: async (): Promise<Bank[]> => {
      const res = await fetchApi<unknown>('/finance/banking/connections/');
      return z.array(BankSchema).parse(res);
  },
  disconnectBank: (connectionId: string): Promise<GenericSuccess> =>
      fetchApi<GenericSuccess>(`/finance/banking/connections/${encodeURIComponent(connectionId)}/`, { method: 'DELETE' }),
  forceSyncBank: async (connectionId: string): Promise<ForceSyncBankResponse> => {
      const res = await fetchApi<unknown>('/finance/banking/force-sync/', {
          method: 'POST',
          body: JSON.stringify({ connection_id: connectionId }),
      });
      return ForceSyncBankResponseSchema.parse(res);
  },
  getBankingTransactions: (): Promise<BankTransaction[]> => fetchApi<BankTransaction[]>('/finance/banking/transactions/'),
  getSpanishInstitutions: async (country = 'ES'): Promise<BankInstitution[]> => {
      const normalizedCountry = encodeURIComponent(country.trim().toUpperCase() || 'ES');
      const res = await fetchApi<unknown>(`/finance/banking/institutions/?country=${normalizedCountry}`);
      return z.array(BankInstitutionSchema).parse(res);
  },
  createBankLinkSession: async (
      payload: CreateBankLinkSessionPayload = {}
  ): Promise<BankLinkSessionResponse> => {
      const validated = CreateBankLinkSessionPayloadSchema.parse({
          ...payload,
          provider: payload.provider ?? 'PLAID',
      });
      const res = await fetchApi<unknown>('/finance/banking/create-link-token/', {
          method: 'POST',
          body: JSON.stringify(validated),
      });
      return BankLinkSessionResponseSchema.parse(res);
  },
  completeBankCallback: async (
      payload: CompleteBankCallbackPayload
  ): Promise<CompleteBankCallbackResponse> => {
      const validated = CompleteBankCallbackPayloadSchema.parse({
          ...payload,
          provider: payload.provider ?? 'PLAID',
      });
      const res = await fetchApi<unknown>('/finance/banking/exchange-public-token/', {
          method: 'POST',
          body: JSON.stringify(validated),
      });
      return CompleteBankCallbackResponseSchema.parse(res);
  },

  getFinanceMetrics: async (): Promise<FinanceMetrics> => {
    const res = await fetchApi<unknown>('/finance/metrics/');
    return FinanceMetricsSchema.parse(res);
  },

  getManualZCloses: async (): Promise<ManualZCloseEntry[]> => {
    const res = await fetchApi<unknown>('/finance/manual-z-closes/');
    return z.array(ManualZCloseEntrySchema).parse(res);
  },

  createManualZClose: async (payload: CreateManualZClosePayload): Promise<ManualZCloseEntry> => {
    const res = await fetchApi<unknown>('/finance/manual-z-closes/', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return ManualZCloseEntrySchema.parse(res);
  },

  getManualBalances: async (): Promise<ManualCashBalanceEntry[]> => {
    const res = await fetchApi<unknown>('/finance/manual-balances/');
    return z.array(ManualCashBalanceEntrySchema).parse(res);
  },

  createManualBalance: async (payload: CreateManualBalancePayload): Promise<ManualCashBalanceEntry> => {
    const res = await fetchApi<unknown>('/finance/manual-balances/', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return ManualCashBalanceEntrySchema.parse(res);
  },

  getFiscalConfig: async (): Promise<FiscalConfig> => {
    const res = await fetchApi<unknown>('/finance/fiscal-config/');
    return FiscalConfigSchema.parse(res);
  },

  updateFiscalConfig: async (payload: FiscalConfigUpdatePayload): Promise<FiscalConfig> => {
    const validated = FiscalConfigUpdateSchema.parse(payload);
    const res = await fetchApi<unknown>('/finance/fiscal-config/', {
      method: 'PATCH',
      body: JSON.stringify(validated),
    });
    return FiscalConfigSchema.parse(res);
  },

  // --- Onboarding & Carga Manual Histórica (3 Meses) ---
  getFinancialBaseline: async (): Promise<BaselinePayloadResponse> => {
      const res = await fetchApi<unknown>('/finance/baseline/');
      return BaselinePayloadResponseSchema.parse(res);
  },

  saveFinancialBaseline: async (payload: SaveBaselinePayload): Promise<BaselinePayloadResponse> => {
      const res = await fetchApi<unknown>('/finance/baseline/', {
          method: 'PUT',
          body: JSON.stringify(payload),
      });
      return BaselinePayloadResponseSchema.parse(res);
  },

  skipBaselineOnboarding: async (): Promise<BaselineSkipResponse> => {
      const res = await fetchApi<unknown>('/finance/baseline/skip/', {
          method: 'POST',
      });
      return BaselineSkipResponseSchema.parse(res);
  },

  quickEstimateBaseline: async (payload: QuickEstimatePayload): Promise<BaselinePayloadResponse> => {
      const res = await fetchApi<unknown>('/finance/baseline/quick-estimate/', {
          method: 'POST',
          body: JSON.stringify(payload),
      });
      return BaselinePayloadResponseSchema.parse(res);
  },

  downloadBaselineTemplate: async (): Promise<void> => {
      const res = await authorizedFetch('/finance/baseline/template/', { method: 'GET' });
      if (!res.ok) {
          const err = await res.json().catch(() => ({})) as { detail?: string; error?: string };
          throw new Error(err.detail || err.error || 'No se pudo descargar la plantilla Excel');
      }
      const blob = await res.blob();
      if (typeof window !== 'undefined') {
          const url = window.URL.createObjectURL(blob);
          const link = document.createElement('a');
          link.href = url;
          link.download = 'simbionte_historico_3_meses.xlsx';
          document.body.appendChild(link);
          link.click();
          link.remove();
          window.URL.revokeObjectURL(url);
      }
  },

  importBaselineExcel: async (file: File): Promise<ExcelImportPreview> => {
      const formData = new FormData();
      formData.append('file', file);
      const res = await fetchApi<unknown>('/finance/baseline/import-excel/', {
          method: 'POST',
          body: formData,
      }, true);
      return ExcelImportPreviewSchema.parse(res);
  },

  recalculateBaseline: async (): Promise<BaselineRecalculateResponse> => {
      const res = await fetchApi<unknown>('/finance/baseline/recalculate/', {
          method: 'POST',
      });
      return BaselineRecalculateResponseSchema.parse(res);
  },

  listAdvisorBaselineLinks: async (): Promise<AdvisorBaselineLink[]> => {
      const res = await fetchApi<unknown>('/finance/baseline/advisor-links/');
      return AdvisorBaselineLinkListResponseSchema.parse(res).links;
  },

  createAdvisorBaselineLink: async (advisorLabel?: string): Promise<AdvisorBaselineLinkCreateResponse> => {
      const res = await fetchApi<unknown>('/finance/baseline/advisor-links/', {
          method: 'POST',
          body: JSON.stringify({ advisor_label: (advisorLabel || '').trim() }),
      });
      return AdvisorBaselineLinkCreateResponseSchema.parse(res);
  },

  revokeAdvisorBaselineLink: async (linkId: string): Promise<AdvisorBaselineLink> => {
      const res = await fetchApi<unknown>(`/finance/baseline/advisor-links/${linkId}/revoke/`, {
          method: 'POST',
      });
      return AdvisorBaselineLinkSchema.parse(res);
  },

  // --- Eficiencia Operativa y Control de Horarios (/efficiency) ---
  getEfficiencyOverview: async (dayOfWeek?: number): Promise<EfficiencyOverview> => {
      const qs = dayOfWeek !== undefined ? `?day_of_week=${dayOfWeek}` : '';
      const res = await fetchApi<unknown>(`/finance/efficiency/${qs}`);
      return EfficiencyOverviewSchema.parse(res);
  },

  updateEfficiencyConfig: async (payload: StaffingConfigUpdatePayload): Promise<EfficiencyOverview> => {
      const res = await fetchApi<unknown>('/finance/efficiency/config/', {
          method: 'PATCH',
          body: JSON.stringify(payload),
      });
      return EfficiencyOverviewSchema.parse(res);
  },

  createStaffShift: async (payload: StaffShiftPayload): Promise<StaffShiftCrudResponse> => {
      const res = await fetchApi<unknown>('/finance/efficiency/shifts/', {
          method: 'POST',
          body: JSON.stringify(payload),
      });
      return StaffShiftCrudResponseSchema.parse(res);
  },

  updateStaffShift: async (id: number, payload: Partial<StaffShiftPayload>): Promise<StaffShiftCrudResponse> => {
      const res = await fetchApi<unknown>(`/finance/efficiency/shifts/${id}/`, {
          method: 'PATCH',
          body: JSON.stringify(payload),
      });
      return StaffShiftCrudResponseSchema.parse(res);
  },

  deleteStaffShift: async (id: number): Promise<GenericSuccess> => {
      await fetchApi<unknown>(`/finance/efficiency/shifts/${id}/`, {
          method: 'DELETE',
      });
      return { success: true };
  },

  importEfficiencySchedule: async (file: File, replaceExisting = false): Promise<EfficiencyImportResponse> => {
      const formData = new FormData();
      formData.append('file', file);
      formData.append('replace_existing', replaceExisting ? 'true' : 'false');
      const res = await fetchApi<unknown>('/finance/efficiency/import/', {
          method: 'POST',
          body: formData,
      }, true);
      return EfficiencyImportResponseSchema.parse(res);
  },

  applyShiftOptimization: async (
      id: number,
      startTime?: string,
      endTime?: string
  ): Promise<EfficiencyOverview> => {
      const body = startTime && endTime ? { start_time: startTime, end_time: endTime } : {};
      const res = await fetchApi<unknown>(`/finance/efficiency/shifts/${id}/apply-ai/`, {
          method: 'POST',
          body: JSON.stringify(body),
      });
      return EfficiencyOverviewSchema.parse(res);
  },

  // --- Escandallos, Ingeniería de Menú y Mermas (/costs) ---
  getMenuEngineering: async (): Promise<MenuEngineeringResponse> => {
      const res = await fetchApi<unknown>('/finance/menu-engineering/');
      return MenuEngineeringResponseSchema.parse(res);
  },

  createRecipe: async (payload: RecipeCreatePayload): Promise<RecipeDetailResponse> => {
      const res = await fetchApi<unknown>('/finance/menu-engineering/', {
          method: 'POST',
          body: JSON.stringify(payload),
      });
      return RecipeDetailResponseSchema.parse(res);
  },

  deleteRecipe: async (id: number): Promise<GenericSuccess> => {
      await fetchApi<unknown>(`/finance/menu-engineering/${id}/`, {
          method: 'DELETE',
      });
      return { success: true };
  },

  getWasteLogs: async (): Promise<WasteLogItem[]> => {
      const res = await fetchApi<unknown>('/finance/waste-logs/');
      return z.array(WasteLogItemSchema).parse(res);
  },

  createWasteLog: async (payload: WasteLogCreatePayload): Promise<WasteLogItem> => {
      const res = await fetchApi<unknown>('/finance/waste-logs/', {
          method: 'POST',
          body: JSON.stringify(payload),
      });
      return WasteLogItemSchema.parse(res);
  },

  getInventoryItems: async (): Promise<InventoryItemOption[]> => {
      const res = await fetchApi<unknown>('/finance/inventory/');
      if (Array.isArray(res)) {
          return z.array(InventoryItemOptionSchema).parse(res);
      }
      const paginated = z.object({ results: z.array(InventoryItemOptionSchema) }).parse(res);
      return paginated.results;
  },

  sendChatMessage: async (payload: CFOChatRequestPayload): Promise<CFOChatResponse> => {
      const sanitizedPayload = CFOChatRequestSchema.parse({
          message: payload.message.trim().slice(0, 1000),
          history: (payload.history ?? [])
              .slice(-6)
              .map((turn) => ({
                  role: turn.role,
                  content: turn.content.trim().slice(0, 1500),
              }))
              .filter((turn) => turn.content.length > 0),
      });

      let res: Response;
      try {
          res = await authorizedFetch(`${API_URL}/dashboard/chat/`, {
              method: 'POST',
              body: JSON.stringify(sanitizedPayload),
          });
      } catch {
          throw new ChatApiError(
              'Error de comunicación con la Mente Central. Verifica tu conexión e inténtalo de nuevo.',
              0,
              'network_error'
          );
      }

      if (!res.ok) {
          const errBody = (await res.json().catch(() => ({}))) as Record<string, unknown>;
          const code = typeof errBody.error === 'string' ? errBody.error : undefined;

          if (res.status === 429) {
              throw new ChatApiError(
                  extractApiErrorMessage(
                      errBody,
                      'Has alcanzado el límite de 15 consultas por minuto al CFO IA. Espera unos segundos antes de volver a intentarlo.'
                  ),
                  429,
                  code ?? 'rate_limit_exceeded'
              );
          }
          if (res.status === 401) {
              throw new ChatApiError('Sesión expirada o no autorizada.', 401, code ?? 'unauthorized');
          }
          if (res.status === 403) {
              throw new ChatApiError(
                  extractApiErrorMessage(errBody, 'Acceso restringido por aislamiento de cuenta o permisos RBAC.'),
                  403,
                  code ?? 'forbidden'
              );
          }
          throw new ChatApiError(
              extractApiErrorMessage(errBody, `Error HTTP ${res.status} al consultar al CFO IA.`),
              res.status,
              code
          );
      }

      const data: unknown = await res.json();
      return CFOChatResponseSchema.parse(data);
  },
};

async function throwAdvisorError(res: Response): Promise<never> {
    const body = (await res.json().catch(() => ({}))) as {
        error?: string;
        detail?: string;
        errors?: string[];
        code?: string;
    };
    const msg =
        (Array.isArray(body.errors) && body.errors.length > 0 ? body.errors.join(' ') : null) ||
        body.detail ||
        body.error ||
        `Error HTTP ${res.status}`;
    throw new AdvisorApiError(msg, res.status, body.code);
}

export const realAdvisorApi = {
    getSession: async (token: string): Promise<AdvisorPortalSession> => {
        const res = await fetch(`${API_URL}/finance/baseline/advisor-portal/session/`, {
            method: 'GET',
            headers: {
                'X-Advisor-Token': token,
                Accept: 'application/json',
            },
            cache: 'no-store',
        });
        if (!res.ok) await throwAdvisorError(res);
        const data: unknown = await res.json();
        return AdvisorPortalSessionSchema.parse(data);
    },

    downloadTemplate: async (token: string): Promise<void> => {
        const res = await fetch(`${API_URL}/finance/baseline/advisor-portal/template/`, {
            method: 'GET',
            headers: {
                'X-Advisor-Token': token,
            },
            cache: 'no-store',
        });
        if (!res.ok) await throwAdvisorError(res);
        const blob = await res.blob();
        if (typeof window !== 'undefined') {
            const url = window.URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = url;
            link.download = 'simbionte_plantilla_gestoria_3m.xlsx';
            document.body.appendChild(link);
            link.click();
            link.remove();
            window.URL.revokeObjectURL(url);
        }
    },

    importExcel: async (token: string, file: File): Promise<ExcelImportPreview> => {
        const formData = new FormData();
        formData.append('file', file);
        const res = await fetch(`${API_URL}/finance/baseline/advisor-portal/import-excel/`, {
            method: 'POST',
            headers: {
                'X-Advisor-Token': token,
            },
            body: formData,
            cache: 'no-store',
        });
        if (!res.ok) await throwAdvisorError(res);
        const data: unknown = await res.json();
        return ExcelImportPreviewSchema.parse(data);
    },

    submitBaseline: async (
        token: string,
        payload: AdvisorPortalSubmitPayload
    ): Promise<AdvisorPortalSubmitResponse> => {
        const res = await fetch(`${API_URL}/finance/baseline/advisor-portal/submit/`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Advisor-Token': token,
                Accept: 'application/json',
            },
            body: JSON.stringify(payload),
            cache: 'no-store',
        });
        if (!res.ok) await throwAdvisorError(res);
        const data: unknown = await res.json();
        return AdvisorPortalSubmitResponseSchema.parse(data);
    },
};

// ---------------------------------------------------------------------------
// POS / TPV — Integración de Sistemas de Punto de Venta
// ---------------------------------------------------------------------------

export const posApi = {
  /** GET /api/v1/pos/connections/ */
  getConnections: (signal?: AbortSignal): Promise<POSConnection[]> =>
    fetchApi<POSConnection[]>('/pos/connections/', { signal }),

  /** GET /api/v1/pos/connections/<id>/ — Para polling de sync_status */
  getConnectionById: (id: number, signal?: AbortSignal): Promise<POSConnection> =>
    fetchApi<POSConnection>(`/pos/connections/${id}/`, { signal }),

  /** POST /api/v1/pos/connect/ — 202 Accepted + dispara Celery */
  connect: (payload: POSConnectPayload): Promise<POSConnection & { _message: string }> =>
    fetchApi<POSConnection & { _message: string }>('/pos/connect/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  /** DELETE /api/v1/pos/disconnect/<id>/ — Conserva histórico */
  disconnect: (id: number): Promise<{ detail: string }> =>
    fetchApi<{ detail: string }>(`/pos/disconnect/${id}/`, { method: 'DELETE' }),

  /** GET /api/v1/pos/poster/auth/ */
  getPosterAuthUrl: (): Promise<{ auth_url: string }> =>
    fetchApi<{ auth_url: string }>('/pos/poster/auth/'),
};
