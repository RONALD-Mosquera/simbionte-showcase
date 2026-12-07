"use client"

import { useEffect, useState } from "react"
import { KPIWidget } from "@/features/dashboard/components/KPIWidget"
import { SecondaryMetrics } from "@/features/dashboard/components/SecondaryMetrics"
import { AlertsSummaryWidget } from "@/features/dashboard/components/AlertsSummaryWidget"
import { SavingsGraph } from "@/features/dashboard/components/SavingsGraph"
import { CostsPreviewWidget } from "@/features/dashboard/components/CostsPreviewWidget"
import Link from "next/link"
import { api } from "@/services/api"

import { useSearchParams } from "next/navigation"
import { toast } from "sonner"

export default function Home() {
  const [metrics, setMetrics] = useState<Awaited<ReturnType<typeof api.getDashboardMetrics>> | null>(null);
  const searchParams = useSearchParams();

  useEffect(() => {
    const fetchData = async () => {
      try {
        // Handle mock payment success
        const sessionId = searchParams.get('session_id');
        if (sessionId) {
          await api.confirmPayment(sessionId);
          // Refresh data or show success message
          if (typeof window !== 'undefined') {
             // Redirigir para limpiar la URL
             window.history.replaceState({}, '', '/demo');
             // Reload briefly to update subscription status in header/ui
             window.location.reload();
          }
        }

        const data = await api.getDashboardMetrics();
        setMetrics(data);
      } catch {
        toast.error("Error al cargar métricas del simulador");
      }
    };
    void fetchData();
  }, [searchParams]);

  return (
    <div className="space-y-8 pb-4">
      <section>
        <KPIWidget 
          grossMargin={metrics?.gross_margin} 
          trend={metrics?.gross_margin_trend}
          foodCost={metrics?.food_cost}
          foodCostTarget={metrics?.food_cost_target}
        />
      </section>

      <section>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <AlertsSummaryWidget alerts={metrics?.alerts} />
            <CostsPreviewWidget 
              value={metrics?.food_cost}
              target={metrics?.food_cost_target}
              trend={metrics?.food_cost_trend}
            />
        </div>
      </section>

      {/* New Modules Shortcuts */}
      <section className="grid grid-cols-2 gap-4">
         <Link href="/efficiency" className="block">
           <div className="p-4 rounded-xl bg-blue-500/10 border border-blue-500/20 hover:bg-blue-500/20 transition-colors cursor-pointer h-full">
              <div className="flex items-center gap-2 mb-2">
                 <span className="text-xl">⚡</span>
                 <h3 className="font-semibold text-blue-400">Eficiencia</h3>
              </div>
              <p className="text-xs text-muted-foreground">Smart Staffing optimizado al 85%</p>
           </div>
         </Link>

         <Link href="/finance" className="block">
           <div className="p-4 rounded-xl bg-violet-500/10 border border-violet-500/20 hover:bg-violet-500/20 transition-colors cursor-pointer h-full">
              <div className="flex items-center gap-2 mb-2">
                 <span className="text-xl">🛡️</span>
                 <h3 className="font-semibold text-violet-400">Finanzas</h3>
              </div>
              <p className="text-xs text-muted-foreground">Riesgo fiscal bajo (85/100)</p>
           </div>
         </Link>
      </section>

      <section>
        <SecondaryMetrics />
      </section>

      <section>
        <SavingsGraph totalSavings={metrics?.weekly_savings} />
      </section>
    </div>
  );
}
