"use client"

import { useEffect, useState } from "react"
import { KPIWidget } from "@/features/dashboard/components/KPIWidget"
import { SecondaryMetrics } from "@/features/dashboard/components/SecondaryMetrics"
import { AlertsSummaryWidget } from "@/features/dashboard/components/AlertsSummaryWidget"
import { ProactiveNudges } from "@/features/dashboard/components/ProactiveNudges"
import { SavingsGraph } from "@/features/dashboard/components/SavingsGraph"
import { CostsPreviewWidget } from "@/features/dashboard/components/CostsPreviewWidget"
import { MetricCardSkeleton, SecondaryMetricCardSkeleton, ChartContainerSkeleton, Skeleton } from "@/components/ui"
import Link from "next/link"
import { api, BillingApiError } from '@/services/apiGateway';
import { Zap, ChevronRight, ShieldAlert, EyeOff, FileSpreadsheet, Landmark, MonitorSpeaker, ArrowRight, FileDown, Lock } from "lucide-react"

import { useSearchParams, useRouter } from "next/navigation"
import { PwaOrchestrator } from "@/components/modals/PwaOrchestrator"
import { useAuthStore } from "@/stores/authStore"
import { authApi } from "@/features/auth/api/authApi"
import { resolveFeatureFlags } from "@/lib/featureFlags"
import { toast } from "sonner"

export default function Home() {
  const user = useAuthStore((state) => state.user);
  const flags = resolveFeatureFlags(user);
  const isOnTrial = user?.subscription_status === 'ON_TRIAL';
  const [loading, setLoading] = useState(true);
  const [exportingReport, setExportingReport] = useState(false);
  const [metrics, setMetrics] = useState<Awaited<ReturnType<typeof api.getDashboardMetrics>> | null>(null);
  const searchParams = useSearchParams();
  const router = useRouter();

  const handleExportReportCsv = async () => {
    if (exportingReport) return;
    setExportingReport(true);
    try {
      await api.exportDashboardReportCsv();
      toast.success("Informe ejecutivo exportado en CSV");
    } catch (error: unknown) {
      if (error instanceof BillingApiError && error.code === 'trial_export_locked') {
        return;
      }
      toast.error(error instanceof Error ? error.message : "No se pudo exportar el informe ejecutivo.");
    } finally {
      setExportingReport(false);
    }
  };

  useEffect(() => {
    const fetchData = async () => {
      let isRedirecting = false;
      try {
        const sessionId = searchParams.get('session_id');
        const checkoutStatus = searchParams.get('checkout');
        if (sessionId || checkoutStatus === 'success') {
          isRedirecting = true;
          toast.success(
            checkoutStatus === 'success'
              ? "Suscripción activada. Actualizando estado de tu perfil..."
              : "Pago procesado. Actualizando estado de tu suscripción..."
          );
          try {
            const updatedUser = await authApi.getProfile();
            if (updatedUser) {
              useAuthStore.getState().setUser(updatedUser);
            }
          } catch {
            // Transient profile refresh failure shouldn't block dashboard load
          }
          router.replace('/');
          return;
        }

        const data = await api.getDashboardMetrics();
        setMetrics(data);
        if (data.is_bank_connected !== undefined) {
           useAuthStore.getState().setBankConnected(data.is_bank_connected);
        }
      } catch {
        toast.error("Error al sincronizar métricas del restaurante", {
          description: "No se pudieron obtener las métricas actualizadas de la mente central.",
        });
      } finally {
        if (!isRedirecting) {
          setLoading(false);
        }
      }
    };
    void fetchData();
  }, [searchParams, router]);

  return (
    <div className="space-y-4 md:space-y-8 pb-4">
      <PwaOrchestrator />

      {!loading && metrics?.data_source === 'none' && (
        <section className="rounded-2xl border border-amber-500/40 bg-gradient-to-br from-amber-950/35 via-zinc-950 to-zinc-950 p-4 md:p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4 shadow-lg shadow-amber-950/20">
          <div className="flex items-start gap-3">
            <div className="p-2.5 rounded-xl bg-amber-500/15 border border-amber-500/30 text-amber-300 shrink-0">
              <EyeOff className="w-5 h-5" />
            </div>
            <div className="space-y-1">
              <div className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-amber-300">
                Modo Ciego Activo · Sin datos operativos aún
              </div>
              <p className="text-xs md:text-sm text-zinc-300">
                Activa tu CFO IA en 3 minutos cargando tus últimos 3 meses cerrados (web o Excel) o escanea tus primeras facturas.
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <Link
              href="/finance/baseline"
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#00FF66] hover:bg-[#00d957] text-black text-xs font-bold transition-colors"
            >
              <FileSpreadsheet className="w-4 h-4" />
              Activar CFO en 3 min
              <ArrowRight className="w-3.5 h-3.5" />
            </Link>
            {flags.openBanking && (
              <Link
                href="/connect-bank"
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-white/10 text-zinc-200 text-xs font-medium transition-colors"
              >
                <Landmark className="w-3.5 h-3.5 text-emerald-400" />
                Banco
              </Link>
            )}
            {flags.posIntegration && (
              <Link
                href="/connect-tpv"
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-white/10 text-zinc-200 text-xs font-medium transition-colors"
              >
                <MonitorSpeaker className="w-3.5 h-3.5 text-violet-400" />
                TPV
              </Link>
            )}
          </div>
        </section>
      )}

      {!loading && metrics?.data_source === 'manual_baseline' && (
        <section className="rounded-xl border border-cyan-500/25 bg-cyan-950/20 px-4 py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs text-cyan-200">
            <FileSpreadsheet className="w-4 h-4 text-cyan-400 shrink-0" />
            <span>
              Origen activo: <strong className="text-white">Baseline Declarado (No Auditado Fiscalmente)</strong> · Calibrado con tu histórico 3M.
            </span>
          </div>
          <div className="flex items-center gap-3 text-xs shrink-0">
            <Link href="/finance/baseline" className="font-semibold text-[#00FF66] hover:underline">
              Ajustar histórico 3M
            </Link>
            {flags.posIntegration && (
              <>
                <span className="text-zinc-600">·</span>
                <Link href="/connect-tpv" className="text-zinc-300 hover:text-white hover:underline">
                  Conectar TPV en vivo
                </Link>
              </>
            )}
          </div>
        </section>
      )}

      <section>
        {!loading && (
          <div className="flex justify-end mb-2">
            <button
              type="button"
              disabled={exportingReport}
              onClick={() => void handleExportReportCsv()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-white/10 bg-zinc-900/70 hover:bg-zinc-800 px-3 py-1.5 text-xs font-semibold text-zinc-200 hover:text-white transition-colors disabled:opacity-50"
            >
              {isOnTrial ? <Lock className="w-3.5 h-3.5 text-amber-400" /> : <FileDown className="w-3.5 h-3.5 text-[#00FF66]" />}
              Exportar Informe Ejecutivo CSV
            </button>
          </div>
        )}
        {loading ? (
          <MetricCardSkeleton />
        ) : (
          <KPIWidget 
            grossMargin={metrics?.gross_margin} 
            trend={metrics?.gross_margin_trend}
            foodCost={metrics?.food_cost}
            foodCostTarget={metrics?.food_cost_target}
          />
        )}
      </section>

      <section>
        {!loading && (
          <ProactiveNudges
            alerts={metrics?.alerts}
            dataSource={metrics?.data_source}
          />
        )}
      </section>

      <section>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {loading ? (
            <>
              <div className="p-5 rounded-2xl bg-zinc-950/50 border border-white/5 space-y-3 min-h-[160px]">
                <Skeleton className="w-36 h-5 rounded" />
                <Skeleton className="w-full h-16 rounded-xl" />
                <div className="grid grid-cols-2 gap-2">
                  <Skeleton className="h-8 rounded-lg" />
                  <Skeleton className="h-8 rounded-lg" />
                </div>
              </div>
              <div className="p-5 rounded-2xl bg-zinc-950/50 border border-white/5 space-y-3 min-h-[160px]">
                <Skeleton className="w-32 h-5 rounded" />
                <Skeleton className="w-24 h-8 rounded" />
                <Skeleton className="w-40 h-4 rounded opacity-60" />
              </div>
            </>
          ) : (
            <>
              <AlertsSummaryWidget alerts={metrics?.alerts} />
              <CostsPreviewWidget 
                value={metrics?.food_cost}
                target={metrics?.food_cost_target}
                trend={metrics?.food_cost_trend}
                dataSource={metrics?.data_source}
              />
            </>
          )}
        </div>
      </section>

      {/* Action Shortcut: Eficiencia */}
      <section>
          <Link href="/efficiency" className="block w-full">
            <div className="p-4 rounded-xl bg-gradient-to-r from-blue-600/20 to-indigo-600/20 border border-blue-500/30 hover:border-blue-400/50 hover:from-blue-600/30 hover:to-indigo-600/30 transition-all cursor-pointer flex items-center justify-between shadow-lg shadow-blue-900/20 group">
               <div className="flex items-center gap-3 md:gap-4">
                  <div className="p-2.5 bg-blue-500/20 rounded-lg group-hover:scale-110 transition-transform">
                      <Zap className="w-6 h-6 text-blue-400" />
                  </div>
                  <div>
                      <h3 className="font-bold text-md md:text-lg text-white">Gestionar Eficiencia Operativa</h3>
                      <p className="text-xs md:text-sm text-blue-200/70">Optimiza tus turnos y reduce costes laborales</p>
                  </div>
               </div>
               <div className="p-2 bg-blue-500/20 rounded-full group-hover:bg-blue-500/30 transition-colors">
                  <ChevronRight className="w-5 h-5 text-blue-400" />
               </div>
            </div>
          </Link>
      </section>
      {/* Other Modules Shortcuts */}
      <section className="grid grid-cols-1 gap-4">
         <Link href="/finance" className="block">
           <div className="p-4 rounded-xl bg-violet-500/10 border border-violet-500/20 hover:bg-violet-500/20 transition-colors cursor-pointer h-full flex items-center gap-4">
              <div className="p-2.5 bg-violet-500/20 rounded-lg">
                 <ShieldAlert className="w-6 h-6 text-violet-400" />
              </div>
              <div>
                 <h3 className="font-semibold text-violet-400">Salud Financiera</h3>
                 <p className="text-xs text-muted-foreground">
                   {loading
                     ? "Cargando diagnóstico fiscal..."
                     : metrics?.data_source === 'none' || metrics?.fiscal_health_score == null
                     ? "Sin datos fiscales aún · Activa tu CFO"
                     : `Score fiscal: ${metrics.fiscal_health_score}/100`}
                 </p>
              </div>
           </div>
         </Link>
      </section>
      <section>
        {loading ? (
          <div className="grid grid-cols-2 gap-3 md:gap-4">
            <SecondaryMetricCardSkeleton />
            <SecondaryMetricCardSkeleton />
          </div>
        ) : (
          <SecondaryMetrics
            cashBalance={metrics?.cash_balance}
            posSales={metrics?.pos_sales_today}
            dataSource={metrics?.data_source}
          />
        )}
      </section>

      <section>
        {loading ? (
          <ChartContainerSkeleton height="h-[180px] md:h-[240px]" />
        ) : (
          <SavingsGraph
            totalSavings={metrics?.weekly_savings}
            dataSource={metrics?.data_source}
          />
        )}
      </section>
    </div>
  );
}
