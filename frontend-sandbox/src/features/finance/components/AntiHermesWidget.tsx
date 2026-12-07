import { Card } from "@/components/ui/card"
import { ShieldCheck, ShieldAlert } from "lucide-react"

export interface RiskyMovementItem {
  id?: number | string;
  description: string;
  amount: number;
  date?: string;
  [key: string]: unknown;
}

interface AntiHermesWidgetProps {
    healthScore?: number;
    riskyMovements?: RiskyMovementItem[] | unknown[];
}

export function AntiHermesWidget({ healthScore, riskyMovements = [] }: AntiHermesWidgetProps) {
  // Si no llega puntuación, asumimos estado neutro o carga
  const score = healthScore !== undefined ? healthScore : 0;
  const movements = riskyMovements as RiskyMovementItem[];
  
  // Color del score
  let scoreColor = "text-emerald-500";
  let borderColor = "border-emerald-500/20";
  let activeBorder = "border-emerald-500";
  
  if (score < 50) {
      scoreColor = "text-red-500";
      borderColor = "border-red-500/20";
      activeBorder = "border-red-500";
  } else if (score < 80) {
      scoreColor = "text-yellow-500";
      borderColor = "border-yellow-500/20";
      activeBorder = "border-yellow-500";
  }

  return (
    <Card className="p-6 flex flex-col">
      <div className="mb-6">
        <h3 className="text-lg font-semibold flex items-center gap-2">
          <ShieldCheck className={scoreColor} />
          Salud Fiscal (Anti-HERMES)
        </h3>
        <p className="text-sm text-muted-foreground">Monitorización de movimientos de efectivo</p>
      </div>

      <div className="flex flex-col items-center justify-center py-8 mb-6">
        <div className={`relative w-36 h-36 flex items-center justify-center rounded-full border-8 ${borderColor}`}>
             <div className={`absolute inset-0 rounded-full border-8 border-transparent border-t-current border-r-current rotate-45 ${activeBorder} opacity-60`}></div>
             <div className="text-center">
                 <span className={`text-4xl font-bold ${scoreColor}`}>{score}</span>
                 <span className="block text-xs text-muted-foreground mt-1">Puntos</span>
             </div>
        </div>
      </div>

      <div className="space-y-3">
         <h4 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">Alertas Activas</h4>
         
         {movements && movements.length > 0 ? (
             movements.map((movement, index) => (
                 <div key={movement.id?.toString() || `movement-${index}`} className="flex items-center justify-between p-3 bg-destructive/10 border border-destructive/20 rounded-lg">
                     <div className="flex items-center gap-3">
                         <div className="p-2 bg-background rounded-full text-destructive">
                             <ShieldAlert size={16} />
                         </div>
                         <div>
                             <p className="text-sm font-semibold text-destructive-foreground">{movement.description}</p>
                             <p className="text-xs opacity-70">{movement.date}</p>
                         </div>
                     </div>
                     <span className="font-mono font-bold text-destructive">{movement.amount}€</span>
                 </div>
             ))
         ) : (
             <div className="text-center py-6 text-muted-foreground bg-muted/20 rounded-lg border border-dashed">
                 <p className="text-xs">Sin movimientos de riesgo detectados</p>
             </div>
         )}
      </div>
    </Card>
  )
}
