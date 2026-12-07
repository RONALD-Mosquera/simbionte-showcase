"use client"

import { ChevronRight } from "lucide-react"
import { Card } from "@/components/ui/card"
import Link from "next/link"
import { cn } from "@/lib/utils"

interface APIAlert {
  id: number;
  type: string;
  severity: 'LOW' | 'MEDIUM' | 'CRITICAL' | string;
  description: string;
  created_at: string;
}

interface AlertsSummaryWidgetProps {
  alerts?: APIAlert[];
}

export function AlertsSummaryWidget({ alerts = [] }: AlertsSummaryWidgetProps) {
  // Use props alerts if available, otherwise fallback to mock (or empty)
  // For MVP integration visualization we default to handling the passed alerts
  
  const displayAlerts = alerts.length > 0 ? alerts : [];

  const highPriorityAlert = displayAlerts.find(a => a.severity === 'CRITICAL');
  const otherAlerts = displayAlerts.filter(a => a.id !== highPriorityAlert?.id).slice(0, 2);

  const getTitle = (type: string) => {
    if (type === 'MERMA_RISK') return 'Riesgo de Merma';
    if (type === 'FRAUD_DETECTED') return 'Posible Fraude';
    if (type === 'PRICE_SPIKE') return 'Subida de Precio';
    return type;
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-end">
        <h3 className="text-lg font-bold flex items-center gap-2">
          Acciones Pendientes
          <span className="flex h-5 w-5 items-center justify-center rounded-full bg-destructive text-[10px] font-bold text-white">
            {displayAlerts.length}
          </span>
        </h3>
        <Link href="/alerts" className="text-xs text-primary hover:text-primary/80 font-medium flex items-center">
          Ver todas <ChevronRight className="w-3 h-3 ml-1" />
        </Link>
      </div>

      {highPriorityAlert ? (
        <Card className="p-4 bg-destructive/10 border-destructive/20 relative overflow-hidden group hover:bg-destructive/15 transition-colors cursor-pointer">
          <div className="absolute left-0 top-0 bottom-0 w-1 bg-destructive"></div>
          <div className="flex justify-between items-start">
            <div>
              <span className="text-xs font-bold text-destructive uppercase tracking-wider mb-1 block">Prioridad Alta</span>
              <h4 className="font-bold text-sm text-foreground">{getTitle(highPriorityAlert.type)}</h4>
              <p className="text-xs text-muted-foreground mt-1 max-w-[80%] line-clamp-2">
                {highPriorityAlert.description}
              </p>
            </div>
            <span className="text-xs font-mono font-bold text-foreground bg-background/50 px-2 py-1 rounded">
              Detectado
            </span>
          </div>
        </Card>
      ) : (
        // Fallback or Empty State
        <Card className="p-4 border-dashed border-white/10 bg-white/5 flex items-center justify-center text-muted-foreground text-sm">
            No hay alertas críticas
        </Card>
      )}
      
      {/* Resumen mini de otros */}
      <div className="grid grid-cols-2 gap-2 text-xs">
         {otherAlerts.map(alert => (
           <div key={alert.id} className={cn(
             "border p-2 rounded-lg font-medium text-center truncate",
             alert.type === 'OPPORTUNITY' ? "bg-emerald-500/10 border-emerald-500/20 text-emerald-400" :
             alert.severity === 'CRITICAL' ? "bg-red-500/10 border-red-500/20 text-red-400" :
             "bg-orange-500/10 border-orange-500/20 text-orange-400"
           )}>
              {alert.type === 'OPPORTUNITY' ? '💰' : '⚠️'} {getTitle(alert.type)}
           </div>
         ))}
      </div>
    </div>
  )
}
