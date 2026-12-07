"use client"

import { DollarSign, Wallet } from "lucide-react"
import { Card } from "@/components/ui/card"
import Link from "next/link"

export function SecondaryMetrics() {
  return (
    <div className="grid grid-cols-2 gap-4">
      <Link href="/finance">
        <Card className="p-4 bg-white/5 border-white/5 hover:bg-white/10 transition-colors cursor-pointer">
          <div className="flex items-center gap-3 mb-2">
            <div className="p-2 rounded-lg bg-blue-500/10">
              <Wallet className="w-4 h-4 text-blue-400" />
            </div>
            <span className="text-xs text-muted-foreground font-medium">Flujo de Caja</span>
          </div>
          <div className="text-xl font-bold text-white">24.5k€</div>
          <div className="text-[10px] text-emerald-400">+12% vs mes anterior</div>
        </Card>
      </Link>

      <Link href="/upgrade">
        <Card className="p-4 bg-white/5 border-white/5 hover:bg-white/10 transition-colors cursor-pointer">
          <div className="flex items-center gap-3 mb-2">
            <div className="p-2 rounded-lg bg-purple-500/10">
              <DollarSign className="w-4 h-4 text-purple-400" />
            </div>
            <span className="text-xs text-muted-foreground font-medium">Ventas TPV</span>
          </div>
          <div className="text-xl font-bold text-white">2.8k€</div>
          <div className="text-[10px] text-emerald-400">+8% hoy</div>
        </Card>
      </Link>
    </div>
  )
}
