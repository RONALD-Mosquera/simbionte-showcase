import { create } from 'zustand';
import { toast } from 'sonner';
import {
  api,
  type BaselineCellError,
  type BaselineMonth,
  type BaselineNudgeGenerated,
  type BaselinePayloadResponse,
  type BaselineSummary,
  type BaselineWarning,
  type QuickEstimatePayload,
} from '@/services/api';
import type { HistoricalOnboardingStatus } from '@/features/auth/types';
import { useAuthStore } from '@/stores/authStore';
import {
  ALL_BASELINE_ECONOMIC_FIELDS,
  computeClientSoftWarnings,
  computeSummaryFromMonths,
  parseLocaleDecimal,
  type BaselineNumericField,
} from '@/features/finance/baseline/baselineUtils';

const EMPTY_SUMMARY: BaselineSummary = {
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

function syncAuthOnboardingStatus(status: HistoricalOnboardingStatus) {
  const authState = useAuthStore.getState();
  const user = authState.user;
  if (!user) return;
  if (user.restaurant) {
    authState.setUser({
      ...user,
      restaurant: {
        ...user.restaurant,
        historical_onboarding_status: status,
      },
    });
  }
}

function buildMonthSubmitPayload(
  month: BaselineMonth
): Partial<BaselineMonth> & { period_year: number; period_month: number } {
  const payload: Partial<BaselineMonth> & { period_year: number; period_month: number } = {
    period_year: month.period_year,
    period_month: month.period_month,
    source: month.source || 'MANUAL_WEB',
    currency: month.currency || 'EUR',
    opening_days: Number(month.opening_days || 26),
  };

  for (const field of ALL_BASELINE_ECONOMIC_FIELDS) {
    const raw = month[field];
    if (raw === undefined || raw === null || raw === '') {
      payload[field] = null;
      continue;
    }
    const parsed = parseLocaleDecimal(raw);
    if (parsed !== null && !Number.isNaN(parsed)) {
      payload[field] = parsed.toFixed(2);
    } else {
      payload[field] = String(raw);
    }
  }
  return payload;
}

function monthMatchesPeriod(m: BaselineMonth, periodKey: string): boolean {
  const key = m.period_key || `${m.period_year}-${String(m.period_month).padStart(2, '0')}`;
  return key === periodKey;
}

function normalizeCellValueForState(
  field: BaselineNumericField,
  rawValue: string
): string | number | null {
  if (field === 'opening_days') {
    const cleaned = rawValue.replace(/[^\d]/g, '');
    if (!cleaned) return 26;
    const n = Number.parseInt(cleaned, 10);
    return Number.isFinite(n) ? Math.min(31, Math.max(1, n)) : 26;
  }
  return rawValue === '' ? null : rawValue;
}

export interface BaselineState {
  historicalOnboardingStatus: HistoricalOnboardingStatus;
  months: BaselineMonth[];
  draftMonths: BaselineMonth[];
  previewMonths: BaselineMonth[] | null;
  previewFileSha256: string | null;
  warnings: BaselineWarning[];
  cellErrors: BaselineCellError[];
  summary: BaselineSummary;
  nudgesGenerated: BaselineNudgeGenerated[];
  isDirty: boolean;
  isLoading: boolean;
  isSaving: boolean;
  isImporting: boolean;
  showAhaMoment: boolean;

  fetchBaseline: () => Promise<BaselinePayloadResponse | null>;
  updateCell: (periodKey: string, field: BaselineNumericField, rawValue: string) => void;
  saveDraft: () => Promise<boolean>;
  confirmBaseline: () => Promise<boolean>;
  runQuickEstimate: (payload: QuickEstimatePayload) => Promise<boolean>;
  skipOnboarding: () => Promise<HistoricalOnboardingStatus | null>;
  downloadTemplate: () => Promise<void>;
  uploadExcelForPreview: (file: File) => Promise<boolean>;
  applyExcelPreview: (confirmAfterApply?: boolean) => Promise<boolean>;
  discardExcelPreview: () => void;
  recalculate: () => Promise<void>;
  dismissAhaMoment: () => void;
  reset: () => void;
}

export const useBaselineStore = create<BaselineState>((set, get) => ({
  historicalOnboardingStatus: 'PENDING',
  months: [],
  draftMonths: [],
  previewMonths: null,
  previewFileSha256: null,
  warnings: [],
  cellErrors: [],
  summary: EMPTY_SUMMARY,
  nudgesGenerated: [],
  isDirty: false,
  isLoading: false,
  isSaving: false,
  isImporting: false,
  showAhaMoment: false,

  fetchBaseline: async () => {
    set({ isLoading: true });
    try {
      const res = await api.getFinancialBaseline();
      syncAuthOnboardingStatus(res.historical_onboarding_status);
      set({
        historicalOnboardingStatus: res.historical_onboarding_status,
        months: res.months,
        draftMonths: res.months,
        previewMonths: null,
        previewFileSha256: null,
        warnings: res.warnings,
        cellErrors: [],
        summary: res.summary,
        isDirty: false,
      });
      return res;
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'No se pudo cargar el histórico 3M';
      toast.error(msg);
      return null;
    } finally {
      set({ isLoading: false });
    }
  },

  updateCell: (periodKey, field, rawValue) => {
    const { previewMonths, draftMonths, cellErrors } = get();
    const normalizedVal = normalizeCellValueForState(field, rawValue);
    const activeList = previewMonths ?? draftMonths;

    const updatedList = activeList.map((m) => {
      if (!monthMatchesPeriod(m, periodKey)) return m;
      return {
        ...m,
        [field]: normalizedVal,
        source: previewMonths ? 'EXCEL_IMPORT' : m.source === 'QUICK_ESTIMATE' ? 'MANUAL_WEB' : m.source,
      };
    });

    const nextSummary = computeSummaryFromMonths(updatedList);
    const nextWarnings = computeClientSoftWarnings(updatedList);
    const remainingErrors = cellErrors.filter(
      (err) => !(err.period === periodKey && err.field === field)
    );

    if (previewMonths) {
      set({
        previewMonths: updatedList,
        summary: nextSummary,
        warnings: nextWarnings,
        cellErrors: remainingErrors,
        isDirty: true,
      });
    } else {
      set({
        draftMonths: updatedList,
        summary: nextSummary,
        warnings: nextWarnings,
        cellErrors: remainingErrors,
        isDirty: true,
      });
    }
  },

  saveDraft: async () => {
    const { draftMonths, previewFileSha256 } = get();
    set({ isSaving: true });
    try {
      const res = await api.saveFinancialBaseline({
        mode: 'DRAFT',
        months: draftMonths.map(buildMonthSubmitPayload),
        ...(previewFileSha256 ? { file_sha256: previewFileSha256 } : {}),
      });
      syncAuthOnboardingStatus(res.historical_onboarding_status);
      set({
        historicalOnboardingStatus: res.historical_onboarding_status,
        months: res.months,
        draftMonths: res.months,
        warnings: res.warnings,
        summary: res.summary,
        isDirty: false,
      });
      toast.success('Borrador de 3 meses guardado correctamente');
      return true;
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'No se pudo guardar el borrador';
      toast.error(msg);
      return false;
    } finally {
      set({ isSaving: false });
    }
  },

  confirmBaseline: async () => {
    const { draftMonths, previewFileSha256 } = get();
    set({ isSaving: true });
    try {
      const res = await api.saveFinancialBaseline({
        mode: 'CONFIRMED',
        months: draftMonths.map(buildMonthSubmitPayload),
        ...(previewFileSha256 ? { file_sha256: previewFileSha256 } : {}),
      });
      syncAuthOnboardingStatus(res.historical_onboarding_status);
      set({
        historicalOnboardingStatus: res.historical_onboarding_status,
        months: res.months,
        draftMonths: res.months,
        previewMonths: null,
        previewFileSha256: null,
        cellErrors: [],
        warnings: res.warnings,
        summary: res.summary,
        nudgesGenerated: res.nudges_generated ?? [],
        isDirty: false,
        showAhaMoment: true,
      });
      toast.success('Histórico confirmado y KPIs calibrados');
      return true;
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Error al confirmar el histórico';
      toast.error(msg);
      return false;
    } finally {
      set({ isSaving: false });
    }
  },

  runQuickEstimate: async (payload) => {
    set({ isSaving: true });
    try {
      const res = await api.quickEstimateBaseline(payload);
      syncAuthOnboardingStatus(res.historical_onboarding_status);
      set({
        historicalOnboardingStatus: res.historical_onboarding_status,
        months: res.months,
        draftMonths: res.months,
        previewMonths: null,
        previewFileSha256: null,
        cellErrors: [],
        warnings: res.warnings,
        summary: res.summary,
        isDirty: false,
      });
      toast.success('Borrador sectorial de 60s cargado. Puedes ajustarlo antes de confirmar.');
      return true;
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'No se pudo generar la estimación rápida';
      toast.error(msg);
      return false;
    } finally {
      set({ isSaving: false });
    }
  },

  skipOnboarding: async () => {
    set({ isSaving: true });
    try {
      const res = await api.skipBaselineOnboarding();
      syncAuthOnboardingStatus(res.historical_onboarding_status);
      set({ historicalOnboardingStatus: res.historical_onboarding_status });
      return res.historical_onboarding_status;
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'No se pudo omitir este paso';
      toast.error(msg);
      return null;
    } finally {
      set({ isSaving: false });
    }
  },

  downloadTemplate: async () => {
    try {
      await api.downloadBaselineTemplate();
      toast.success('Plantilla Excel descargada: simbionte_historico_3_meses.xlsx');
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Error descargando plantilla Excel';
      toast.error(msg);
    }
  },

  uploadExcelForPreview: async (file) => {
    set({ isImporting: true });
    try {
      const preview = await api.importBaselineExcel(file);
      set({
        previewMonths: preview.months,
        previewFileSha256: preview.file_sha256,
        cellErrors: preview.cell_errors,
        warnings: preview.warnings,
        summary: computeSummaryFromMonths(preview.months),
      });
      if (preview.has_errors) {
        toast.warning(
          `Excel cargado con ${preview.cell_errors.length} errores de celda. Corrígelos en la tabla antes de confirmar.`
        );
      } else {
        toast.success('Excel validado en preview. Revisa los cambios resaltados y confirma.');
      }
      return true;
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Error validando el archivo .xlsx';
      toast.error(msg);
      return false;
    } finally {
      set({ isImporting: false });
    }
  },

  applyExcelPreview: async (confirmAfterApply = true) => {
    const { previewMonths, previewFileSha256, cellErrors } = get();
    if (!previewMonths) return false;
    if (cellErrors.length > 0) {
      toast.error('Corrige las celdas con error antes de aplicar la importación.');
      return false;
    }

    set({ isSaving: true });
    try {
      const mode = confirmAfterApply ? 'CONFIRMED' : 'DRAFT';
      const res = await api.saveFinancialBaseline({
        mode,
        months: previewMonths.map(buildMonthSubmitPayload),
        ...(previewFileSha256 ? { file_sha256: previewFileSha256 } : {}),
      });
      syncAuthOnboardingStatus(res.historical_onboarding_status);
      set({
        historicalOnboardingStatus: res.historical_onboarding_status,
        months: res.months,
        draftMonths: res.months,
        previewMonths: null,
        previewFileSha256: null,
        cellErrors: [],
        warnings: res.warnings,
        summary: res.summary,
        nudgesGenerated: res.nudges_generated ?? [],
        isDirty: false,
        showAhaMoment: confirmAfterApply,
      });
      toast.success(
        confirmAfterApply
          ? 'Datos de Excel confirmados y KPIs calculados'
          : 'Datos de Excel aplicados al borrador'
      );
      return true;
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'No se pudo aplicar la importación';
      toast.error(msg);
      return false;
    } finally {
      set({ isSaving: false });
    }
  },

  discardExcelPreview: () => {
    const { draftMonths } = get();
    set({
      previewMonths: null,
      previewFileSha256: null,
      cellErrors: [],
      summary: computeSummaryFromMonths(draftMonths),
      warnings: computeClientSoftWarnings(draftMonths),
    });
    toast.info('Importación Excel descartada. Se mantiene tu borrador anterior.');
  },

  recalculate: async () => {
    set({ isSaving: true });
    try {
      const res = await api.recalculateBaseline();
      set({ summary: res.summary });
      toast.success(`KPIs recalculados · ${res.nudges_count} alertas evaluadas`);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Error al recalcular KPIs';
      toast.error(msg);
    } finally {
      set({ isSaving: false });
    }
  },

  dismissAhaMoment: () => set({ showAhaMoment: false }),

  reset: () =>
    set({
      historicalOnboardingStatus: 'PENDING',
      months: [],
      draftMonths: [],
      previewMonths: null,
      previewFileSha256: null,
      warnings: [],
      cellErrors: [],
      summary: EMPTY_SUMMARY,
      nudgesGenerated: [],
      isDirty: false,
      isLoading: false,
      isSaving: false,
      isImporting: false,
      showAhaMoment: false,
    }),
}));
