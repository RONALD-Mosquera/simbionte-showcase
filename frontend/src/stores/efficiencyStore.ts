import { create } from 'zustand';
import { api } from '@/services/apiGateway';
import type {
  EfficiencyKPIs,
  EfficiencyOverview,
  HourlyEfficiencyMetric,
  SalesSource,
  StaffingConfig,
  StaffingConfigUpdatePayload,
  StaffShiftItem,
  StaffShiftPayload,
} from '@/features/efficiency/types';

const EMPTY_KPIS: EfficiencyKPIs = {
  current_staff_count: 0,
  active_shifts_count: 0,
  scheduled_today_count: 0,
  avg_sales_per_hour: 0,
  target_sales_per_hour: 150,
  global_efficiency_pct: 0,
  overstaffed_peak_hour: null,
  understaffed_peak_hour: null,
};

type ShiftUpdateInput = Partial<StaffShiftPayload> & {
  optimizedHours?: string;
  saving?: string;
  status?: 'kept' | 'optimized';
};

interface EfficiencyState {
  overview: EfficiencyOverview | null;
  config: StaffingConfig | null;
  salesSource: SalesSource;
  kpis: EfficiencyKPIs;
  hourlyMetrics: HourlyEfficiencyMetric[];
  shifts: StaffShiftItem[];
  isLoading: boolean;
  isMutating: boolean;
  error: string | null;
  applyOverview: (overview: EfficiencyOverview) => void;
  fetchOverview: (dayOfWeek?: number) => Promise<void>;
  updateConfig: (payload: StaffingConfigUpdatePayload) => Promise<void>;
  createShift: (payload: StaffShiftPayload) => Promise<void>;
  updateShift: (id: number, payload: ShiftUpdateInput) => Promise<void>;
  deleteShift: (id: number) => Promise<void>;
  importFile: (file: File, replaceExisting?: boolean) => Promise<number>;
  applyOptimization: (id: number, startTime?: string, endTime?: string) => Promise<void>;
  reset: () => void;
}

export const useEfficiencyStore = create<EfficiencyState>((set, get) => ({
  overview: null,
  config: null,
  salesSource: 'none',
  kpis: EMPTY_KPIS,
  hourlyMetrics: [],
  shifts: [],
  isLoading: false,
  isMutating: false,
  error: null,

  applyOverview: (overview) => {
    set({
      overview,
      config: overview.config,
      salesSource: overview.sales_source,
      kpis: overview.kpis,
      hourlyMetrics: overview.hourly_metrics,
      shifts: overview.shifts,
      error: null,
    });
  },

  fetchOverview: async (dayOfWeek?: number) => {
    set({ isLoading: true, error: null });
    try {
      const overview = await api.getEfficiencyOverview(dayOfWeek);
      get().applyOverview(overview);
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Error cargando eficiencia operativa.';
      set({ error: message });
    } finally {
      set({ isLoading: false });
    }
  },

  updateConfig: async (payload) => {
    set({ isMutating: true, error: null });
    try {
      const overview = await api.updateEfficiencyConfig(payload);
      get().applyOverview(overview);
    } catch (err) {
      const message = err instanceof Error ? err.message : 'No se pudo guardar la configuración.';
      set({ error: message });
      throw err;
    } finally {
      set({ isMutating: false });
    }
  },

  createShift: async (payload) => {
    set({ isMutating: true, error: null });
    try {
      await api.createStaffShift(payload);
      const overview = await api.getEfficiencyOverview();
      get().applyOverview(overview);
    } catch (err) {
      const message = err instanceof Error ? err.message : 'No se pudo crear el turno.';
      set({ error: message });
      throw err;
    } finally {
      set({ isMutating: false });
    }
  },

  updateShift: async (id, payload) => {
    set({ isMutating: true, error: null });
    try {
      const { optimizedHours, saving: _saving, status: _status, ...crudPayload } = payload;
      if (Object.keys(crudPayload).length > 0) {
        await api.updateStaffShift(id, crudPayload);
        const overview = await api.getEfficiencyOverview();
        get().applyOverview(overview);
      } else {
        if (typeof optimizedHours !== 'string' || optimizedHours.trim().length === 0) {
          throw new Error('Horario optimizado no válido para aplicar al turno.');
        }
        const overview = await api.applyShiftOptimization(id);
        get().applyOverview(overview);
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : 'No se pudo actualizar el turno.';
      set({ error: message });
      throw err;
    } finally {
      set({ isMutating: false });
    }
  },

  deleteShift: async (id) => {
    set({ isMutating: true, error: null });
    try {
      await api.deleteStaffShift(id);
      const overview = await api.getEfficiencyOverview();
      get().applyOverview(overview);
    } catch (err) {
      const message = err instanceof Error ? err.message : 'No se pudo eliminar el turno.';
      set({ error: message });
      throw err;
    } finally {
      set({ isMutating: false });
    }
  },

  importFile: async (file, replaceExisting = false) => {
    set({ isMutating: true, error: null });
    try {
      const res = await api.importEfficiencySchedule(file, replaceExisting);
      get().applyOverview(res.overview);
      return res.imported_count;
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Error al importar el cuadrante.';
      set({ error: message });
      throw err;
    } finally {
      set({ isMutating: false });
    }
  },

  applyOptimization: async (id, startTime, endTime) => {
    set({ isMutating: true, error: null });
    try {
      const overview = await api.applyShiftOptimization(id, startTime, endTime);
      get().applyOverview(overview);
    } catch (err) {
      const message = err instanceof Error ? err.message : 'No se pudo aplicar la optimización.';
      set({ error: message });
      throw err;
    } finally {
      set({ isMutating: false });
    }
  },

  reset: () =>
    set({
      overview: null,
      config: null,
      salesSource: 'none',
      kpis: EMPTY_KPIS,
      hourlyMetrics: [],
      shifts: [],
      isLoading: false,
      isMutating: false,
      error: null,
    }),
}));
