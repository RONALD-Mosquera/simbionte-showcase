import axios, { AxiosError, type InternalAxiosRequestConfig } from 'axios';

export const BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
export const API_BASE = `${BASE_URL}/api/v1/auth`;

export const apiClient = axios.create({
  baseURL: API_BASE,
  headers: {
    'Content-Type': 'application/json',
  },
});

interface RetryableRequestConfig extends InternalAxiosRequestConfig {
  _retry?: boolean;
}

let refreshInFlight: Promise<string | null> | null = null;

function clearAdminSessionAndNotify(): void {
  if (typeof window === 'undefined') return;
  sessionStorage.removeItem('admin_access_token');
  sessionStorage.removeItem('admin_refresh_token');
  sessionStorage.removeItem('admin_user');
  window.dispatchEvent(new CustomEvent('admin:unauthorized'));
}

async function refreshAdminAccessToken(): Promise<string | null> {
  if (typeof window === 'undefined') return null;
  if (refreshInFlight) return refreshInFlight;

  const refreshToken = sessionStorage.getItem('admin_refresh_token');
  if (!refreshToken) return null;

  refreshInFlight = (async () => {
    try {
      const response = await axios.post<{ access?: string; refresh?: string }>(
        `${API_BASE}/token/refresh/`,
        { refresh: refreshToken },
        { headers: { 'Content-Type': 'application/json' } }
      );
      const nextAccess = response.data?.access;
      if (!nextAccess) return null;
      sessionStorage.setItem('admin_access_token', nextAccess);
      if (response.data?.refresh) {
        sessionStorage.setItem('admin_refresh_token', response.data.refresh);
      }
      return nextAccess;
    } catch {
      return null;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

// Interceptor para inyectar JWT token
apiClient.interceptors.request.use(
  (config) => {
    if (typeof window !== 'undefined') {
      const token = sessionStorage.getItem('admin_access_token');
      if (token) {
        config.headers.Authorization = `Bearer ${token}`;
      }
    }
    return config;
  },
  (error) => Promise.reject(error)
);

// Interceptor para gestionar 401 con auto-refresh single-flight resiliente
apiClient.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const originalRequest = error.config as RetryableRequestConfig | undefined;
    const isRefreshEndpoint = Boolean(originalRequest?.url?.includes('/token/refresh/'));

    if (
      error.response?.status === 401 &&
      typeof window !== 'undefined' &&
      originalRequest &&
      !originalRequest._retry &&
      !isRefreshEndpoint
    ) {
      originalRequest._retry = true;
      const newToken = await refreshAdminAccessToken();
      if (newToken) {
        originalRequest.headers.Authorization = `Bearer ${newToken}`;
        return apiClient(originalRequest);
      }
      clearAdminSessionAndNotify();
    } else if (error.response?.status === 401 && typeof window !== 'undefined') {
      clearAdminSessionAndNotify();
    }
    return Promise.reject(error);
  }
);

export interface AdminRestaurantItem {
  id: number;
  restaurant_name: string;
  owner_full_name?: string;
  owner_email?: string;
  owner_phone?: string;
  tax_id?: string | null;
  is_pro?: boolean;
  current_invoice_count?: number;
  plan_name?: string;
  subscription_plan?: string;
  subscription_status?: string;
  has_paid_subscription?: boolean;
  beta_expires_at?: string | null;
  beta_monthly_invoice_limit?: number | null;
  beta_days_remaining?: number | null;
  legal_accepted?: boolean;
  ocr_used_month?: number;
  ocr_limit_month?: number;
  ocr_errors_count?: number;
  ai_cost_eur_month?: number;
  last_invoice_at?: string | null;
  status: string;
  created_at: string;
  temporary_password?: string;
  login_email?: string;
  app_url?: string;
}

export interface AdminTelemetrySummary {
  ai_calls_month: number;
  ai_cost_eur_month: number;
  global_ai_cap_eur: number;
  global_ai_cap_pct: number;
  cache_hit_rate_pct: number;
  ocr_errors_7d: number;
  fiscal_risk_count?: number | string | null;
  waste_detected_count?: number | string | null;
  ai_avg_response_time?: string | null;
}

export interface BetaCohortSummary {
  total_beta_locals: number;
  active_beta_locals: number;
  expiring_soon_15d: number;
  pending_legal_consent: number;
}

export interface SalesRepConversionItem {
  restaurant_ref: string;
  subscription_status: string;
  has_paid_subscription: boolean;
  subscription_plan: string;
  sales_rep_code: string;
  created_at: string;
}

export interface SalesRepConversionsResponse {
  sales_rep_code: string;
  total_referred: number;
  on_trial_count: number;
  active_paid_count: number;
  cancelled_count: number;
  conversions: SalesRepConversionItem[];
}

export async function getSalesRepConversions(repCode?: string): Promise<SalesRepConversionsResponse> {
  const trimmed = repCode?.trim();
  const res = await apiClient.get<SalesRepConversionsResponse>('/sales-rep/conversions/', {
    params: trimmed ? { rep: trimmed } : undefined,
  });
  return res.data;
}
