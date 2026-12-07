"use client"

import { TrendingUp, Target, Lock } from "lucide-react"
import { Card } from "@/components/ui/card"
import { cn } from "@/lib/utils"

interface KPIWidgetProps {
  grossMargin?: number | null;
  trend?: string | number | null;
  foodCost?: number | null;
  foodCostTarget?: number | null;
}

export function KPIWidget({ 
  grossMargin = 0, 
  trend = 0, 
  foodCost = 0, 
  foodCostTarget = 30 
}: KPIWidgetProps) {
  const isGrossMarginRestricted = grossMargin === null;
  const isFoodCostRestricted = foodCost === null;
  const isTrendRestricted = trend === null;

  const safeGrossMargin = typeof grossMargin === 'number' && Number.isFinite(grossMargin) ? grossMargin : 0;
  const safeFoodCost = typeof foodCost === 'number' && Number.isFinite(foodCost) ? foodCost : 0;
  const safeFoodCostTarget =
    typeof foodCostTarget === 'number' && Number.isFinite(foodCostTarget) && foodCostTarget > 0
      ? foodCostTarget
      : 30;
  const safeTrend = trend ?? 0;

  // Calcular porcentaje de la barra de progreso (foodCost vs target)
  // Si foodCost es 0 (sin datos) o está restringido, mantener barra en 0% para no mostrar progreso engañoso
  const progress =
    !isFoodCostRestricted && safeFoodCost > 0
      ? Math.min(Math.max((safeFoodCostTarget / safeFoodCost) * 100, 5), 100)
      : 0;
  const isOverBudget = !isFoodCostRestricted && safeFoodCost > safeFoodCostTarget;
  const isPositiveTrend =
    !isTrendRestricted &&
    (typeof safeTrend === 'number'
      ? safeTrend > 0
      : String(safeTrend).startsWith('+') && String(safeTrend) !== '+0%');
  const isNeutralTrend =
    isTrendRestricted ||
    (typeof safeTrend === 'number'
      ? safeTrend === 0
      : String(safeTrend) === '0' || String(safeTrend) === '0%');

  return (
    <Card className="relative overflow-hidden border border-white/5 bg-zinc-950/50 backdrop-blur-xl p-5 md:p-8 shadow-2xl group">
      {/* Background radial gradient decoration */}
      <div className="absolute -right-20 -top-20 w-64 h-64 bg-emerald-500/10 rounded-full blur-[100px] pointer-events-none group-hover:bg-emerald-500/20 transition-all duration-700" />
      <div className="absolute -left-20 -bottom-20 w-64 h-64 bg-indigo-500/10 rounded-full blur-[100px] pointer-events-none group-hover:bg-indigo-500/20 transition-all duration-700" />

      <div className="relative z-10">
        <div className="flex justify-between items-center mb-6">
          <div className="flex flex-col">
            <h2 className="text-zinc-500 text-xs font-bold uppercase tracking-[0.2em]">Margen Bruto</h2>
            <p className="text-zinc-400 text-[10px] mt-0.5">Rendimiento Operativo Real</p>
          </div>
          <div className={cn(
            "flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-black border backdrop-blur-md",
            isNeutralTrend
              ? "text-zinc-400 bg-white/5 border-white/10"
              : isPositiveTrend
              ? "text-emerald-400 bg-emerald-400/10 border-emerald-500/20" 
              : "text-rose-400 bg-rose-400/10 border-rose-500/20"
          )}>
            {isTrendRestricted ? (
              <>
                <Lock className="w-3.5 h-3.5" />
                Acceso restringido
              </>
            ) : (
              <>
                <TrendingUp className="w-3.5 h-3.5" /> 
                {typeof safeTrend === 'number' ? `${safeTrend > 0 ? '+' : ''}${safeTrend}%` : safeTrend}
              </>
            )}
          </div>
        </div>
        
        <div className="flex items-baseline gap-2 mb-6 md:mb-8">
          <span className="text-5xl md:text-6xl font-black text-white tracking-tighter drop-shadow-2xl">
            {isGrossMarginRestricted ? (
              <span className="text-zinc-500">—</span>
            ) : (
              <>
                {safeGrossMargin}
                <span className="text-xl md:text-2xl text-zinc-600 ml-1 font-medium">%</span>
              </>
            )}
          </span>
        </div>

        {/* AI Optimized Progress Section */}
        <div className="space-y-4 pt-4 border-t border-white/5">
          <div className="flex justify-between items-end">
            <div className="flex items-center gap-2">
               <div className="p-1.5 rounded-lg bg-zinc-900 border border-white/5">
                 <Target className="w-3.5 h-3.5 text-zinc-400" />
               </div>
               <div className="flex flex-col">
                 <span className="text-[10px] text-zinc-500 font-bold uppercase">Coste Food</span>
                 <span
                   className={cn(
                     "text-sm font-bold",
                     isFoodCostRestricted
                       ? "text-zinc-400"
                       : isOverBudget
                       ? "text-rose-400"
                       : "text-emerald-400"
                   )}
                 >
                   {isFoodCostRestricted ? '—' : `${safeFoodCost}%`}
                 </span>
               </div>
            </div>
            <div className="text-right">
              <span className="block text-[10px] text-zinc-500 font-bold uppercase">Objetivo</span>
              <span className="text-sm font-bold text-white">
                &lt;{safeFoodCostTarget}%
              </span>
            </div>
          </div>
          
          <div className="relative h-2.5 w-full bg-black/40 rounded-full overflow-hidden border border-white/5">
            {/* Pulsing glow line */}
            <div 
              className={cn(
                "h-full rounded-full transition-all duration-1000 ease-out relative",
                isOverBudget 
                  ? "bg-gradient-to-r from-rose-500 to-orange-500 shadow-[0_0_15px_rgba(244,63,94,0.4)]" 
                  : "bg-gradient-to-r from-emerald-500 to-indigo-500 shadow-[0_0_15px_rgba(16,185,129,0.4)]"
              )}
              style={{ width: `${progress}%` }}
            >
               <div className="absolute inset-0 bg-gradient-to-b from-white/20 to-transparent" />
            </div>
          </div>
        </div>
      </div>
    </Card>
  )
}
