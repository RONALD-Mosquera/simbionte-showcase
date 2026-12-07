import { Card } from "@/components/ui/card"
import { ShieldCheck, ShieldAlert } from "lucide-react"

export interface RiskyMovementItem {
  id?: number | string
  description: string
  amount: number
  date?: string
  [key: string]: unknown
}

interface AntiHermesWidgetProps {
  healthScore?: number | null
  hasAuditData?: boolean
  riskyMovements?: RiskyMovementItem[] | unknown[]
}

export function AntiHermesWidget({
  healthScore,
  hasAuditData = false,
  riskyMovements = [],
}: AntiHermesWidgetProps) {
  const isNeutral = !hasAuditData || healthScore === undefined || healthScore === null
  const score = isNeutral ? null : healthScore
  const movements = riskyMovements as RiskyMovementItem[]

  let scoreColor = "text-zinc-400"
  let borderColor = "border-zinc-700/60"
  let activeBorder = "border-zinc-600/40"

  if (score !== null) {
    if (score < 50) {
      scoreColor = "text-red-500"
      borderColor = "border-red-500/20"
      activeBorder = "border-red-500"
    } else if (score < 80) {
      scoreColor = "text-yellow-500"
      borderColor = "border-yellow-500/20"
      activeBorder = "border-yellow-500"
    } else {
      scoreColor = "text-emerald-500"
      borderColor = "border-emerald-500/20"
      activeBorder = "border-emerald-500"
    }
  }

  return (
    <Card className="p-4 md:p-6 flex flex-col">
      <div className="mb-4 md:mb-6">
        <h3 className="text-base md:text-lg font-semibold flex items-center gap-2">
          <ShieldCheck className={scoreColor} />
          Salud Fiscal (Anti-HERMES)
        </h3>
        <p className="text-xs md:text-sm text-muted-foreground">Monitorización de movimientos de efectivo</p>
      </div>

      <div className="flex flex-col items-center justify-center py-6 md:py-8 mb-4 md:mb-6">
        <div className={`relative w-28 h-28 md:w-36 md:h-36 flex items-center justify-center rounded-full border-8 ${borderColor}`}>
          <div className={`absolute inset-0 rounded-full border-8 border-transparent border-t-current border-r-current rotate-45 ${activeBorder} opacity-60`} />
          <div className="text-center px-2">
            <span className={`text-3xl md:text-4xl font-bold ${scoreColor}`}>
              {score !== null ? score : "—"}
            </span>
            <span className="block text-[10px] md:text-xs text-muted-foreground mt-1">
              {score !== null ? "Puntos" : "Sin datos auditables aún"}
            </span>
          </div>
        </div>
      </div>

      <div className="space-y-3">
        <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">Alertas Activas</h4>

        {movements && movements.length > 0 ? (
          movements.map((movement, index) => (
            <div
              key={movement.id?.toString() || `movement-${index}`}
              className="flex items-center justify-between gap-2 p-2 md:p-3 bg-destructive/10 border border-destructive/20 rounded-lg"
            >
              <div className="flex items-center gap-2 md:gap-3 min-w-0">
                <div className="p-2 bg-background rounded-full text-destructive shrink-0">
                  <ShieldAlert size={16} />
                </div>
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-destructive-foreground truncate">{movement.description}</p>
                  {movement.date && <p className="text-xs opacity-70">{movement.date}</p>}
                </div>
              </div>
              <span className="font-mono font-bold text-destructive shrink-0">{movement.amount}€</span>
            </div>
          ))
        ) : (
          <div className="text-center py-6 text-muted-foreground bg-muted/20 rounded-lg border border-dashed">
            <p className="text-xs">
              {isNeutral ? "Sin datos auditables para analizar aún" : "Sin movimientos de riesgo detectados"}
            </p>
          </div>
        )}
      </div>
    </Card>
  )
}
