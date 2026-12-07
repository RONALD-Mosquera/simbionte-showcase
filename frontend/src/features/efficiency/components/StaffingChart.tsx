'use client';

import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Card } from '@/components/ui/card';
import { BarChart3 } from 'lucide-react';
import { useEfficiencyStore } from '@/stores/efficiencyStore';
import type { HourlyEfficiencyMetric } from '@/features/efficiency/types';

interface ChartTooltipProps {
  active?: boolean;
  payload?: Array<{ payload: HourlyEfficiencyMetric }>;
}

function CustomStaffingTooltip({ active, payload }: ChartTooltipProps) {
  if (!active || !payload || payload.length === 0) return null;
  const row = payload[0]?.payload;
  if (!row) return null;

  return (
    <div className="rounded-xl border border-white/10 bg-[#141417] p-3 text-xs shadow-2xl space-y-1.5 min-w-[180px]">
      <p className="font-bold text-white border-b border-white/10 pb-1">
        Franja {row.hour}
      </p>
      <div className="flex items-center justify-between gap-4">
        <span className="text-indigo-300">Programado:</span>
        <span className="font-mono font-bold text-white">{row.staff_scheduled} emp</span>
      </div>
      <div className="flex items-center justify-between gap-4">
        <span className="text-emerald-300">Óptimo (IA):</span>
        <span className="font-mono font-bold text-white">{row.staff_optimized} emp</span>
      </div>
      <div className="flex items-center justify-between gap-4">
        <span className="text-zinc-400">Ventas:</span>
        <span className="font-mono font-semibold text-zinc-100">{row.sales.toFixed(0)}€</span>
      </div>
      <div className="flex items-center justify-between gap-4">
        <span className="text-zinc-400">Eficiencia:</span>
        <span className="font-mono font-semibold text-amber-300">{row.efficiency.toFixed(0)}€/emp</span>
      </div>
    </div>
  );
}

export function StaffingChart() {
  const hourlyMetrics = useEfficiencyStore((state) => state.hourlyMetrics);
  const kpis = useEfficiencyStore((state) => state.kpis);
  const salesSource = useEfficiencyStore((state) => state.salesSource);
  const isLoading = useEfficiencyStore((state) => state.isLoading);

  const isEmpty =
    !isLoading &&
    kpis.active_shifts_count === 0 &&
    salesSource === 'none';

  return (
    <Card className="p-4 md:p-6">
      <div className="mb-4 md:mb-6 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
        <div>
          <h3 className="text-base md:text-lg font-semibold leading-tight mb-1">
            Eficiencia de Personal (Smart Staffing)
          </h3>
          <p className="text-[10px] md:text-sm text-muted-foreground">
            Comparativa: Personal Programado vs Óptimo según Demanda
          </p>
        </div>
        <span className="inline-flex items-center self-start sm:self-auto px-2.5 py-1 rounded-full text-[10px] font-semibold border border-white/10 bg-white/5 text-zinc-300">
          {salesSource === 'pos_live'
            ? 'Fuente: TPV en vivo (30d)'
            : salesSource === 'manual_estimate'
              ? 'Fuente: Estimación manual'
              : 'Sin ventas configuradas'}
        </span>
      </div>

      <div className="h-[220px] md:h-[300px] w-full min-w-0">
        {isLoading && hourlyMetrics.length === 0 ? (
          <div className="h-full w-full rounded-xl bg-white/5 animate-pulse" />
        ) : isEmpty || hourlyMetrics.length === 0 ? (
          <div className="h-full w-full rounded-xl border border-dashed border-white/10 bg-black/20 flex flex-col items-center justify-center text-center p-6 gap-2">
            <BarChart3 className="w-8 h-8 text-zinc-500" />
            <p className="text-sm font-semibold text-zinc-300">
              Aún no hay turnos ni ventas registradas
            </p>
            <p className="text-xs text-zinc-500 max-w-md">
              Añade turnos manualmente o importa tu cuadrante CSV/XLSX, y configura tus estimaciones de ventas/hora o conecta tu TPV.
            </p>
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={hourlyMetrics} margin={{ top: 5, right: 20, left: 0, bottom: 5 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.1)" />
              <XAxis
                dataKey="hour"
                stroke="#888888"
                fontSize={12}
                tickLine={false}
                axisLine={false}
              />
              <YAxis
                allowDecimals={false}
                stroke="#888888"
                fontSize={12}
                tickLine={false}
                axisLine={false}
                label={{ value: 'Staff', angle: -90, position: 'insideLeft' }}
              />
              <Tooltip
                content={<CustomStaffingTooltip />}
                cursor={{ fill: 'rgba(255,255,255,0.05)' }}
              />
              <Legend />
              <Bar dataKey="staff_scheduled" name="Programado" fill="#8884d8" radius={[4, 4, 0, 0]} />
              <Bar dataKey="staff_optimized" name="Óptimo (IA)" fill="#82ca9d" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>

      <div className="mt-4 grid grid-cols-3 gap-2 md:gap-4 text-center">
        <div className="p-2 md:p-3 bg-red-500/10 rounded-lg border border-red-500/20 flex flex-col items-center justify-center">
          <span className="block text-xl md:text-2xl font-bold text-red-500">
            {isEmpty ? '—' : kpis.overstaffed_peak_hour || '—'}
          </span>
          <span className="text-[9px] md:text-xs text-muted-foreground leading-tight mt-1">
            Sobre-dimensionado
          </span>
        </div>
        <div className="p-2 md:p-3 bg-yellow-500/10 rounded-lg border border-yellow-500/20 flex flex-col items-center justify-center">
          <span className="block text-xl md:text-2xl font-bold text-yellow-500">
            {isEmpty ? '—' : kpis.understaffed_peak_hour || '—'}
          </span>
          <span className="text-[9px] md:text-xs text-muted-foreground leading-tight mt-1">
            Infra-dimensionado
          </span>
        </div>
        <div className="p-2 md:p-3 bg-emerald-500/10 rounded-lg border border-emerald-500/20 flex flex-col items-center justify-center">
          <span className="block text-xl md:text-2xl font-bold text-emerald-500">
            {isEmpty ? '0%' : `${kpis.global_efficiency_pct}%`}
          </span>
          <span className="text-[9px] md:text-xs text-muted-foreground leading-tight mt-1">
            Eficiencia Global
          </span>
        </div>
      </div>
    </Card>
  );
}
