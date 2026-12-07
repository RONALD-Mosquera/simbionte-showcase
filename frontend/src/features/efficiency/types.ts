export type StaffRole =
  | 'COCINA'
  | 'SALA'
  | 'BARRA'
  | 'ENCARGADO'
  | 'DELIVERY'
  | 'OTROS';

export type SalesSource = 'pos_live' | 'manual_estimate' | 'none';

export interface StaffingConfig {
  opening_time: string; // "HH:MM"
  closing_time: string; // "HH:MM"
  target_sales_per_staff_hour: number;
  hourly_sales_estimates: Record<string, number>;
  updated_at?: string | null;
}

export interface StaffingConfigUpdatePayload {
  opening_time?: string;
  closing_time?: string;
  target_sales_per_staff_hour?: number;
  hourly_sales_estimates?: Record<string, number>;
}

export interface StaffShiftItem {
  id: number;
  staff_label: string;
  role: StaffRole;
  role_display: string;
  hourly_cost: number | null;
  start_time: string;
  end_time: string;
  second_start_time: string | null;
  second_end_time: string | null;
  day_of_week: number | null;
  is_active: boolean;
  original_hours_label: string;
  original_hours: number;
  optimized_start: string;
  optimized_end: string;
  optimized_hours_label: string;
  optimized_hours: number;
  saving_eur: number | null;
  status: 'kept' | 'optimized';
}

export interface StaffShiftPayload {
  staff_label: string;
  role: StaffRole;
  hourly_cost: number;
  start_time: string;
  end_time: string;
  second_start_time?: string | null;
  second_end_time?: string | null;
  day_of_week?: number | null;
  is_active?: boolean;
}

export interface StaffShiftCrudResponse {
  id: number;
  staff_label: string;
  role: StaffRole;
  hourly_cost: string | number;
  start_time: string;
  end_time: string;
  second_start_time: string | null;
  second_end_time: string | null;
  day_of_week: number | null;
  is_active: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface HourlyEfficiencyMetric {
  hour: string;
  sales: number;
  staff_scheduled: number;
  staff_optimized: number;
  efficiency: number;
  status: 'optimal' | 'overstaffed' | 'understaffed';
}

export interface EfficiencyKPIs {
  current_staff_count: number;
  active_shifts_count: number;
  scheduled_today_count: number;
  avg_sales_per_hour: number;
  target_sales_per_hour: number;
  global_efficiency_pct: number;
  overstaffed_peak_hour: string | null;
  understaffed_peak_hour: string | null;
}

export interface EfficiencyOverview {
  config: StaffingConfig;
  sales_source: SalesSource;
  kpis: EfficiencyKPIs;
  hourly_metrics: HourlyEfficiencyMetric[];
  shifts: StaffShiftItem[];
}

export interface EfficiencyImportResponse {
  imported_count: number;
  overview: EfficiencyOverview;
}

export const STAFF_ROLE_OPTIONS: Array<{ value: StaffRole; label: string }> = [
  { value: 'COCINA', label: 'Cocina' },
  { value: 'SALA', label: 'Sala' },
  { value: 'BARRA', label: 'Barra' },
  { value: 'ENCARGADO', label: 'Encargado' },
  { value: 'DELIVERY', label: 'Delivery' },
  { value: 'OTROS', label: 'Otros' },
];

export interface StaffMetric {
  hour: string;
  sales: number;
  staffScheduled: number;
  staffOptimized: number;
  efficiency: number;
  status: 'optimal' | 'overstaffed' | 'understaffed';
}

export interface SupplyMetric {
  id: string;
  name: string;
  currentUsage: number;
  targetUsage: number;
  unit: string;
  trend: 'up' | 'down' | 'stable';
  cost: number;
}
