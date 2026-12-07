"use client"

import { DollarSign, Wallet } from "lucide-react"
import { Card } from "@/components/ui/card"
import Link from "next/link"
import { useAuthStore } from "@/stores/authStore"
import { resolveFeatureFlags } from "@/lib/featureFlags"

interface SecondaryMetricsProps {
  cashBalance?: number | null;
  posSales?: number | null;
  dataSource?: 'verified_live' | 'manual_baseline' | 'none';
}

function formatCompactEur(amount: number): string {
  if (!Number.isFinite(amount) || amount === 0) return '0 €';
  if (Math.abs(amount) >= 1000) {
    const compact = (amount / 1000).toFixed(1).replace(/\.0$/, '');
    return `${compact}k €`;
  }
  return `${Math.round(amount).toLocaleString('es-ES')} €`;
}

export function SecondaryMetrics({ cashBalance = 0, posSales = 0, dataSource }: SecondaryMetricsProps) {
  const user = useAuthStore((state) => state.user);
  const { posIntegration } = resolveFeatureFlags(user);
  const isCashRestricted = cashBalance === null;
  const isPosRestricted = posSales === null;
  const safeCash = typeof cashBalance === 'number' && Number.isFinite(cashBalance) ? cashBalance : 0;
  const safePosSales = typeof posSales === 'number' && Number.isFinite(posSales) ? posSales : 0;
  const isNoData = dataSource === 'none';

  const cashSubtitle = isCashRestricted
    ? { text: 'Acceso restringido', className: 'text-zinc-500' }
    : isNoData && safeCash === 0
    ? { text: 'Sin datos bancarios', className: 'text-zinc-500' }
    : dataSource === 'manual_baseline' && safeCash > 0
    ? { text: 'Saldo declarado (Baseline)', className: 'text-cyan-400' }
    : safeCash !== 0
    ? { text: 'Saldo cuentas activas', className: 'text-emerald-400' }
    : { text: 'Sin datos bancarios', className: 'text-zinc-500' };

  const posSubtitle = isPosRestricted
    ? { text: 'Acceso restringido', className: 'text-zinc-500' }
    : safePosSales > 0
    ? { text: posIntegration ? 'Ventas netas hoy' : 'Cierres Z / Ventas hoy', className: 'text-emerald-400' }
    : isNoData && safePosSales === 0
    ? { text: posIntegration ? 'TPV sin conectar' : 'Sin cierres Z hoy', className: 'text-zinc-500' }
    : { text: posIntegration ? 'Sin ventas TPV hoy' : 'Sin cierres Z hoy', className: 'text-zinc-500' };

  return (
    <div className="grid grid-cols-2 gap-3 md:gap-4">
      <Link href="/finance">
        <Card className="p-3 md:p-4 bg-white/5 border-white/5 hover:bg-white/10 transition-colors cursor-pointer">
          <div className="flex items-center gap-2 md:gap-3 mb-2">
            <div className="p-1.5 md:p-2 rounded-lg bg-blue-500/10">
              <Wallet className="w-4 h-4 text-blue-400" />
            </div>
            <span className="text-xs text-muted-foreground font-medium">Flujo de Caja</span>
          </div>
          <div className="text-lg md:text-xl font-bold text-white">
            {isCashRestricted ? '—' : formatCompactEur(safeCash)}
          </div>
          <div className={`text-[10px] ${cashSubtitle.className}`}>{cashSubtitle.text}</div>
        </Card>
      </Link>

      <Link href={posIntegration ? "/connect-tpv" : "/history"}>
        <Card className="p-3 md:p-4 bg-white/5 border-white/5 hover:bg-white/10 transition-colors cursor-pointer">
          <div className="flex items-center gap-2 md:gap-3 mb-2">
            <div className="p-1.5 md:p-2 rounded-lg bg-purple-500/10">
              <DollarSign className="w-4 h-4 text-purple-400" />
            </div>
            <span className="text-xs text-muted-foreground font-medium">{posIntegration ? 'Ventas TPV' : 'Ventas Hoy'}</span>
          </div>
          <div className="text-lg md:text-xl font-bold text-white">
            {isPosRestricted ? '—' : formatCompactEur(safePosSales)}
          </div>
          <div className={`text-[10px] ${posSubtitle.className}`}>{posSubtitle.text}</div>
        </Card>
      </Link>
    </div>
  )
}
