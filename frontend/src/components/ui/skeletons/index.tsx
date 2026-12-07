import React from "react";
import { Skeleton } from "../Skeleton";
import { cn } from "@/lib/utils";

/**
 * Skeleton para tarjeta KPI principal (Margen Bruto, Costes Food, etc.)
 * Preserva altura idéntica a KPIWidget (min-h-[240px]) para CLS = 0.
 */
export function MetricCardSkeleton({ className }: { className?: string }) {
  return (
    <div
      role="status"
      aria-busy="true"
      className={cn(
        "rounded-2xl border border-white/5 bg-zinc-950/50 backdrop-blur-xl p-5 md:p-8 space-y-6 relative overflow-hidden",
        className
      )}
    >
      <div className="flex justify-between items-center">
        <div className="space-y-1.5">
          <Skeleton className="w-28 h-3.5 rounded" />
          <Skeleton className="w-40 h-2.5 rounded opacity-60" />
        </div>
        <Skeleton className="w-20 h-6 rounded-full" />
      </div>

      <div className="flex items-baseline gap-2">
        <Skeleton className="w-44 h-12 md:h-14 rounded-lg" />
      </div>

      <div className="space-y-3 pt-4 border-t border-white/5">
        <div className="flex justify-between items-center">
          <div className="flex items-center gap-2">
            <Skeleton className="w-6 h-6 rounded-md" />
            <div className="space-y-1">
              <Skeleton className="w-16 h-2 rounded" />
              <Skeleton className="w-12 h-3 rounded" />
            </div>
          </div>
          <div className="space-y-1 text-right">
            <Skeleton className="w-14 h-2 rounded ml-auto" />
            <Skeleton className="w-10 h-3 rounded ml-auto" />
          </div>
        </div>
        <Skeleton className="w-full h-2.5 rounded-full" />
      </div>
    </div>
  );
}

/**
 * Skeleton para tarjetas de métricas secundarias (Flujo de caja, Ventas TPV)
 */
export function SecondaryMetricCardSkeleton() {
  return (
    <div
      role="status"
      aria-busy="true"
      className="p-3 md:p-4 rounded-xl bg-white/5 border border-white/5 space-y-2 h-[100px] md:h-[110px]"
    >
      <div className="flex items-center gap-2.5">
        <Skeleton className="w-7 h-7 rounded-lg" />
        <Skeleton className="w-20 h-3 rounded" />
      </div>
      <Skeleton className="w-24 h-6 rounded" />
      <Skeleton className="w-16 h-2.5 rounded opacity-60" />
    </div>
  );
}

/**
 * Skeleton para contenedores de Gráficos Recharts (CashFlowChart, StaffingChart, SavingsGraph)
 * Garantiza CLS = 0 replicando la cabecera, métrica destacada y el lienzo gráfico.
 */
export function ChartContainerSkeleton({
  height = "h-[200px] md:h-[300px]",
  className,
}: {
  height?: string;
  className?: string;
}) {
  return (
    <div
      role="status"
      aria-busy="true"
      className={cn(
        "rounded-2xl border border-white/5 bg-zinc-950/50 backdrop-blur-xl p-4 md:p-6 space-y-4 md:space-y-6 relative overflow-hidden",
        className
      )}
    >
      {/* Cabecera del gráfico */}
      <div className="flex justify-between items-start">
        <div className="space-y-1.5">
          <Skeleton className="w-44 md:w-56 h-5 md:h-6 rounded" />
          <Skeleton className="w-28 md:w-36 h-3 rounded opacity-60" />
        </div>
        <div className="space-y-1 text-right">
          <Skeleton className="w-24 md:w-32 h-6 md:h-7 rounded ml-auto" />
          <Skeleton className="w-16 h-3 rounded opacity-60 ml-auto" />
        </div>
      </div>

      {/* Área del gráfico */}
      <Skeleton variant="chart" className={cn("w-full", height)} />
    </div>
  );
}

/**
 * Skeleton para lista de Alertas Prescriptivas (AlertsList)
 * Evita saltos de layout renderizando 3 tarjetas completas.
 */
export function AlertsListSkeleton({ count = 3 }: { count?: number }) {
  return (
    <div role="status" aria-busy="true" className="grid gap-4">
      {Array.from({ length: count }).map((_, idx) => (
        <div
          key={idx}
          className="rounded-2xl border border-white/5 bg-zinc-950/50 backdrop-blur-md p-4 flex flex-col md:flex-row gap-4 items-start md:items-center justify-between"
        >
          <div className="flex gap-4 items-start flex-1 w-full">
            <Skeleton variant="circular" className="w-12 h-12" />
            <div className="space-y-2 flex-1">
              <div className="flex items-center gap-2">
                <Skeleton className="w-36 h-4 rounded" />
                <Skeleton className="w-14 h-4 rounded-full" />
              </div>
              <Skeleton className="w-full max-w-md h-3 rounded opacity-60" />
              <Skeleton className="w-3/4 max-w-sm h-3 rounded opacity-60" />
            </div>
          </div>

          <div className="flex flex-col md:items-end gap-3 w-full md:w-auto shrink-0 pt-2 md:pt-0 border-t md:border-t-0 border-white/5">
            <Skeleton className="w-24 h-7 rounded" />
            <div className="flex gap-2 w-full md:w-auto">
              <Skeleton className="w-16 h-8 rounded-lg flex-1 md:flex-none" />
              <Skeleton className="w-20 h-8 rounded-lg flex-1 md:flex-none" />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

/**
 * Skeleton para la cuadrícula de integración de TPVs (POSManager)
 */
export function POSGridSkeleton({ count = 4 }: { count?: number }) {
  return (
    <div role="status" aria-busy="true" className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
      {Array.from({ length: count }).map((_, idx) => (
        <div
          key={idx}
          className="rounded-2xl border border-white/5 bg-zinc-950/50 p-6 flex flex-col items-center text-center space-y-4 min-h-[220px]"
        >
          <div className="w-full flex justify-end">
            <Skeleton className="w-16 h-4 rounded-full" />
          </div>
          <Skeleton className="w-14 h-14 rounded-2xl" />
          <div className="space-y-1.5 w-full flex flex-col items-center">
            <Skeleton className="w-24 h-4 rounded" />
            <Skeleton className="w-32 h-3 rounded opacity-60" />
          </div>
          <div className="w-full pt-2 mt-auto">
            <Skeleton className="w-full h-10 rounded-xl" />
          </div>
        </div>
      ))}
    </div>
  );
}

/**
 * Skeleton para filas de operaciones del Ledger Histórico (HistoryPage)
 * Erradica el 'False Empty State'.
 */
export function LedgerHistorySkeleton({ count = 5 }: { count?: number }) {
  return (
    <div role="status" aria-busy="true" className="space-y-3">
      {Array.from({ length: count }).map((_, idx) => (
        <div
          key={idx}
          className="rounded-xl border border-white/5 bg-[#0a0a0a] p-4 flex items-center justify-between gap-4 h-[76px]"
        >
          <div className="flex items-center gap-4 flex-1 min-w-0">
            <Skeleton className="w-12 h-12 rounded-xl shrink-0" />
            <div className="space-y-1.5 flex-1 min-w-0">
              <div className="flex items-center gap-2">
                <Skeleton className="w-32 md:w-44 h-4 rounded" />
                <Skeleton className="w-16 h-3.5 rounded-full" />
              </div>
              <Skeleton className="w-24 md:w-36 h-2.5 rounded opacity-60" />
            </div>
          </div>
          <div className="text-right space-y-1 shrink-0">
            <Skeleton className="w-20 h-5 rounded ml-auto" />
            <Skeleton className="w-12 h-3 rounded opacity-60 ml-auto" />
          </div>
        </div>
      ))}
    </div>
  );
}

/**
 * Skeleton para tarjetas de entidades bancarias conectadas (/connect-bank)
 */
export function BankCardsSkeleton({ count = 3 }: { count?: number }) {
  return (
    <div role="status" aria-busy="true" className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
      {Array.from({ length: count }).map((_, idx) => (
        <div
          key={idx}
          className="rounded-2xl border border-white/5 bg-zinc-900/60 p-6 flex flex-col items-center justify-center text-center relative min-h-[200px] space-y-4"
        >
          <div className="absolute top-4 left-4">
            <Skeleton className="w-16 h-4 rounded-full" />
          </div>
          <div className="absolute top-3 right-3 flex gap-2">
            <Skeleton className="w-7 h-7 rounded-lg" />
            <Skeleton className="w-7 h-7 rounded-lg" />
          </div>

          <Skeleton className="w-16 h-16 rounded-xl mt-4" />
          <div className="space-y-1.5 w-full flex flex-col items-center">
            <Skeleton className="w-28 h-5 rounded" />
            <Skeleton className="w-36 h-3 rounded opacity-60" />
          </div>
        </div>
      ))}
    </div>
  );
}

/**
 * Skeleton para el calendario de racha de 14 días (StreakCalendar)
 */
export function StreakCalendarSkeleton() {
  return (
    <div role="status" aria-busy="true" className="space-y-4">
      <div className="flex items-center justify-between">
        <Skeleton className="w-44 h-5 rounded" />
        <Skeleton className="w-24 h-4 rounded" />
      </div>
      <div className="grid grid-cols-7 gap-2">
        {Array.from({ length: 14 }).map((_, idx) => (
          <Skeleton key={idx} className="aspect-square rounded-lg" />
        ))}
      </div>
    </div>
  );
}

/**
 * Skeleton para la galería de insignias (BadgesGallery)
 */
export function BadgesGallerySkeleton({ count = 4 }: { count?: number }) {
  return (
    <div role="status" aria-busy="true" className="grid grid-cols-2 md:grid-cols-4 gap-4">
      {Array.from({ length: count }).map((_, idx) => (
        <div
          key={idx}
          className="p-4 rounded-xl border border-white/5 bg-white/[0.02] flex flex-col items-center text-center gap-3 min-h-[140px]"
        >
          <Skeleton variant="circular" className="w-12 h-12" />
          <div className="space-y-1.5 w-full flex flex-col items-center">
            <Skeleton className="w-20 h-3.5 rounded" />
            <Skeleton className="w-24 h-2.5 rounded opacity-60" />
          </div>
        </div>
      ))}
    </div>
  );
}

/**
 * Skeleton para la respuesta conversacional en tiempo real del CFO (CfoChat)
 */
export function ChatBubbleSkeleton() {
  return (
    <div
      role="status"
      aria-busy="true"
      className="flex w-fit max-w-[85%] mr-auto items-start gap-3 p-3 rounded-2xl rounded-bl-sm bg-purple-900/10 border border-purple-500/20"
    >
      <Skeleton variant="circular" className="w-6 h-6 shrink-0 mt-0.5 bg-purple-500/20" />
      <div className="space-y-2 flex-1">
        <Skeleton className="w-48 h-3 rounded bg-purple-300/10" />
        <Skeleton className="w-64 h-3 rounded bg-purple-300/10" />
        <Skeleton className="w-32 h-3 rounded bg-purple-300/10" />
      </div>
    </div>
  );
}
