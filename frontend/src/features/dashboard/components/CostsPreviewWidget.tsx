'use client';

import { TrendingDown, TrendingUp } from "lucide-react"
import { Card } from "@/components/ui/card"
import Link from "next/link"

import { cn } from "@/lib/utils"

interface CostsPreviewWidgetProps {
  value?: number | null;
  target?: number | null;
  trend?: number | null;
  dataSource?: 'verified_live' | 'manual_baseline' | 'none';
}

export function CostsPreviewWidget({ value = 0, target = 30, trend = 0, dataSource }: CostsPreviewWidgetProps) {
  const isRestricted = value === null || trend === null;
  const safeValue = typeof value === 'number' && Number.isFinite(value) ? value : 0;
  const safeTarget = typeof target === 'number' && Number.isFinite(target) && target > 0 ? target : 30;
  const safeTrend = typeof trend === 'number' && Number.isFinite(trend) ? trend : 0;
  const hasNoData = isRestricted || dataSource === 'none' || (safeValue === 0 && safeTrend === 0);
  const isGood = safeValue <= safeTarget;

  return (
    <Link href="/costs" className="block h-full">
      <Card className="h-full p-4 md:p-6 relative overflow-hidden group hover:border-emerald-500/50 transition-all cursor-pointer bg-gradient-to-br from-background to-emerald-950/20">
        <div className="flex justify-between items-start mb-3 md:mb-4">
          <h3 className="font-semibold text-sm md:text-base text-muted-foreground flex items-center gap-2">
            Control de Costes
          </h3>
          <div className={cn("px-2 py-1 rounded text-xs font-bold flex items-center gap-1", 
            hasNoData
              ? "bg-zinc-800 text-zinc-400 border border-white/10"
              : isGood ? "bg-emerald-500/10 text-emerald-400" : "bg-red-500/10 text-red-400"
          )}>
            {isRestricted ? 'Acceso restringido' : hasNoData ? 'Sin datos' : isGood ? 'En Objetivo' : 'Desviación'}
          </div>
        </div>

        <div className="flex flex-col gap-1">
          <span className="text-2xl md:text-3xl font-bold tracking-tight text-foreground">
            {isRestricted ? '—' : `${safeValue}%`}
          </span>
          <span className="text-sm text-muted-foreground">
            Food Cost Actual
          </span>
        </div>

        <div className="mt-4 flex items-center gap-2 text-xs">
          {isRestricted ? (
            <span className="text-zinc-500">Métrica restringida por rol</span>
          ) : (
            <>
              <span className={cn("flex items-center font-medium", 
                 hasNoData
                   ? "text-zinc-500"
                   : safeTrend > 0 ? "text-red-400" : "text-emerald-400"
              )}>
                 {safeTrend > 0 ? <TrendingUp size={14} className="mr-1"/> : <TrendingDown size={14} className="mr-1"/>}
                 {Math.abs(safeTrend)}%
              </span>
              <span className="text-muted-foreground/60">vs mes anterior</span>
            </>
          )}
        </div>

        {/* Decorative circle */}
        <div className="absolute -bottom-6 -right-6 w-24 h-24 rounded-full bg-emerald-500/10 blur-xl group-hover:bg-emerald-500/20 transition-colors"></div>
      </Card>
    </Link>
  )
}
