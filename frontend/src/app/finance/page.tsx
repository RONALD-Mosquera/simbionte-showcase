"use client"

import { useEffect, useState, useCallback } from "react"
import { CashFlowChart } from '@/features/finance/components/CashFlowChart'
import { AntiHermesWidget } from '@/features/finance/components/AntiHermesWidget'
import { FiscalProjectionCard } from '@/features/finance/components/FiscalProjectionCard'
import { ActiveIntegrations } from '@/features/finance/components/ActiveIntegrations'
import { Button } from '@/components/ui/button'
import { Skeleton, ChartContainerSkeleton } from '@/components/ui'
import { FileText, ArrowLeft, FileSpreadsheet, ChevronRight, Sparkles } from 'lucide-react'
import { useRouter } from 'next/navigation'
import { api } from '@/services/apiGateway';
import { useChatStore } from '@/store/chatStore';
import { useAuthStore } from '@/stores/authStore';
import { resolveFeatureFlags } from '@/lib/featureFlags';
import { toast } from 'sonner';

export default function FinancePage() {
  const router = useRouter()
  const user = useAuthStore((state) => state.user)
  const flags = resolveFeatureFlags(user)
  const openWithPrompt = useChatStore((state) => state.openWithPrompt)
  const [loading, setLoading] = useState(true)
  const [metrics, setMetrics] = useState<Awaited<ReturnType<typeof api.getFinanceMetrics>> | null>(null)

  const loadMetrics = useCallback(async () => {
    try {
        const data = await api.getFinanceMetrics()
        setMetrics(data)
    } catch {
        toast.error("Error al cargar métricas financieras", {
            description: "No se pudieron obtener los datos de tesorería y saldos en tiempo real.",
        });
    } finally {
        setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadMetrics()
    
    const handleUpdate = () => { void loadMetrics(); }
    window.addEventListener('balanceUpdated', handleUpdate)
    return () => window.removeEventListener('balanceUpdated', handleUpdate)
  }, [loadMetrics])

  return (
    <div className="container mx-auto p-4 md:p-6 space-y-5 md:space-y-8 max-w-6xl">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <Button 
            variant="ghost" 
            size="icon" 
            className="rounded-full"
            onClick={() => router.push('/')}
          >
            <ArrowLeft className="h-6 w-6" />
          </Button>
          <div>
            <div className="flex items-center gap-4 flex-wrap">
              <h1 className="text-2xl md:text-3xl font-bold tracking-tight bg-gradient-to-r from-violet-400 to-violet-200 bg-clip-text text-transparent">
                Gestión Financiera
              </h1>
              <Button 
                onClick={() => router.push('/history')} 
                variant="outline"
                className="bg-zinc-900 border-white/5 text-zinc-300 hover:text-white hover:bg-white/5 h-8 px-3 rounded-full text-xs font-medium shadow-sm"
              >
                <FileText className="w-3.5 h-3.5 mr-1.5 text-violet-400" />
                Historia
              </Button>
            </div>
            <p className="text-xs md:text-sm text-muted-foreground mt-1">
              Control de tesorería y salud fiscal (Anti-HERMES).
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5 shrink-0">
          {flags.cfoChat && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() =>
                openWithPrompt(
                  'Analiza mi tesorería actual, flujo de caja bancario y movimientos de riesgo o facturas pendientes de conciliar.',
                  { domain: 'bank' }
                )
              }
              className="border-violet-500/30 bg-violet-500/10 hover:bg-violet-500/20 text-violet-200 hover:text-white gap-1.5 h-10 px-3.5 rounded-xl text-xs font-semibold"
            >
              <Sparkles className="w-3.5 h-3.5 text-[#00FF66]" />
              Consultar al CFO IA
            </Button>
          )}

          <button
            type="button"
            onClick={() => router.push('/finance/baseline')}
            className="rounded-xl border border-[#00FF66]/30 bg-emerald-950/25 hover:bg-emerald-950/45 px-4 py-2.5 flex items-center justify-between gap-3 text-left transition-colors group shrink-0"
          >
            <div className="flex items-center gap-2.5">
              <div className="p-2 rounded-lg bg-[#00FF66]/15 text-[#00FF66]">
                <FileSpreadsheet className="w-4 h-4" />
              </div>
              <div>
                <p className="text-xs font-bold text-white">Histórico Manual (3 Meses)</p>
                <p className="text-[11px] text-zinc-400">Web o Excel .xlsx · Calibración CFO</p>
              </div>
            </div>
            <ChevronRight className="w-4 h-4 text-zinc-500 group-hover:text-[#00FF66] transition-colors" />
          </button>
        </div>
      </div>

      {loading ? (
        <div className="space-y-8 animate-in fade-in duration-300">
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="lg:col-span-2">
              <ChartContainerSkeleton height="h-[220px] md:h-[320px]" />
            </div>
            <div className="lg:col-span-1 space-y-6">
              <div className="rounded-2xl border border-white/5 bg-zinc-950/50 p-5 md:p-6 space-y-6 min-h-[340px]">
                <div className="space-y-1.5">
                  <Skeleton className="w-44 h-5 rounded" />
                  <Skeleton className="w-56 h-3 rounded opacity-60" />
                </div>
                <div className="flex justify-center py-4">
                  <Skeleton variant="circular" className="w-28 h-28 md:w-36 md:h-36" />
                </div>
                <div className="space-y-2 pt-2">
                  <Skeleton className="w-28 h-3 rounded" />
                  <Skeleton className="w-full h-12 rounded-lg" />
                </div>
              </div>

              <div className="rounded-2xl border border-white/5 bg-zinc-950/50 p-5 md:p-6 space-y-4 min-h-[260px]">
                <div className="flex justify-between items-center">
                  <Skeleton className="w-36 h-5 rounded" />
                  <Skeleton className="w-28 h-7 rounded-lg" />
                </div>
                <div className="space-y-1">
                  <Skeleton className="w-28 h-3 rounded opacity-60" />
                  <Skeleton className="w-36 h-8 rounded" />
                </div>
                <Skeleton className="w-full h-16 rounded-xl" />
              </div>
            </div>
          </div>
        </div>
      ) : (
        <div className="space-y-8">
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                {/* Main Chart: Cashflow */}
                <div className="lg:col-span-2">
                <CashFlowChart 
                    data={metrics?.cashflow_history} 
                    currentBalance={metrics?.current_balance} 
                />
                </div>

                {/* Right Sidebar: Anti-HERMES & Fiscal */}
                <div className="lg:col-span-1 space-y-6">
                  <AntiHermesWidget 
                      healthScore={metrics?.fiscal_health_score} 
                      hasAuditData={metrics?.has_audit_data}
                      riskyMovements={metrics?.risky_movements} 
                  />
                  <FiscalProjectionCard
                      fiscalProjection={metrics?.fiscal_projection}
                      onConfigSaved={loadMetrics}
                  />
                </div>
            </div>

            {/* Active Integrations */}
            {metrics?.active_integrations && metrics.active_integrations.length > 0 && (
              <ActiveIntegrations integrations={metrics.active_integrations} />
            )}
        </div>
      )}

    </div>
  )
}
