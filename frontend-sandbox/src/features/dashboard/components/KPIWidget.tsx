"use client"

import { TrendingUp } from "lucide-react"
import { Card } from "@/components/ui/card"

interface KPIWidgetProps {
  grossMargin?: number;
  trend?: number;
  foodCost?: number;
  foodCostTarget?: number;
}

export function KPIWidget({ 
  grossMargin = 68, 
  trend = 2.4, 
  foodCost = 32, 
  foodCostTarget = 30 
}: KPIWidgetProps) {
  return (
    <Card className="relative overflow-hidden border-none bg-gradient-to-br from-[#1c1c1c] to-[#0f0f0f] p-6 shadow-2xl">
      <div className="relative z-10">
        <div className="flex justify-between items-start mb-2">
          <h2 className="text-muted-foreground text-sm font-medium uppercase tracking-wider">Margen Bruto Hoy</h2>
          <span className="flex items-center text-emerald-400 text-xs font-bold bg-emerald-400/10 px-2 py-1 rounded">
            <TrendingUp className="w-3 h-3 mr-1" /> {trend > 0 ? '+' : ''}{trend}%
          </span>
        </div>
        
        <div className="flex items-baseline gap-2 mb-4">
          <span className="text-5xl font-extrabold text-white tracking-tight">{grossMargin}<span className="text-3xl text-muted-foreground">%</span></span>
        </div>

        {/* Barra de Progreso Objetivo */}
        <div className="space-y-2">
          <div className="flex justify-between text-xs text-muted-foreground">
            <span>Coste Alimentos Actual: <strong className="text-foreground">{foodCost}%</strong></span>
            <span>Objetivo: <strong className="text-foreground">&lt;{foodCostTarget}%</strong></span>
          </div>
          <div className="h-2 w-full bg-secondary rounded-full overflow-hidden">
            <div className="h-full bg-gradient-to-r from-primary to-indigo-500 w-[70%] rounded-full shadow-[0_0_10px_rgba(124,58,237,0.5)]"></div>
          </div>
        </div>
      </div>
      
      {/* Decoración de fondo abstracta */}
      <div className="absolute -top-10 -right-10 w-32 h-32 bg-primary/20 rounded-full blur-3xl pointer-events-none"></div>
    </Card>
  )
}
