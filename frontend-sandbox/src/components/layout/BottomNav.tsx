"use client"

import * as React from "react"
import { Home, Bell, PieChart, Plus } from "lucide-react"
import { cn } from "@/lib/utils"
import Link from "next/link"
import { usePathname } from "next/navigation"

export function BottomNav() {
  const rutaActual = usePathname()
  
  const esActivo = (ruta: string) => rutaActual === ruta

  return (
    <nav className="fixed bottom-0 z-50 w-full border-t border-white/5 bg-[#0a0a0a]/90 backdrop-blur-lg pb-safe pt-2">
      <div className="flex justify-between items-center h-16 px-6 max-w-md mx-auto">
        
        <Link 
          href="/demo"
          className={cn(
            "flex flex-col items-center gap-1 transition-colors",
            esActivo('/demo') ? "text-primary" : "text-muted-foreground hover:text-foreground"
          )}
        >
          <Home className="w-6 h-6" strokeWidth={esActivo('/demo') ? 2.5 : 2} />
          <span className="text-[10px] font-medium">Inicio</span>
        </Link>
        
        <Link 
          href="/alerts"
          className={cn(
            "relative flex flex-col items-center gap-1 transition-colors",
            esActivo('/alerts') ? "text-primary" : "text-muted-foreground hover:text-foreground"
          )}
        >
          <div className="relative">
            <Bell className="w-6 h-6" strokeWidth={esActivo('/alerts') ? 2.5 : 2} />
            {/* Simulación de alerta no leída */}
            <span className="absolute -top-1 -right-1 h-2.5 w-2.5 bg-destructive rounded-full border-2 border-background"></span>
          </div>
          <span className="text-[10px] font-medium">Alertas</span>
        </Link>
        
        {/* Botón de Acción Flotante */}
        <div className="relative -top-5">
          <Link
            href="/upgrade"
            aria-label="Actualizar a Pro"
            className="flex items-center justify-center w-14 h-14 rounded-full bg-gradient-to-r from-primary to-indigo-600 shadow-[0_0_15px_rgba(124,58,237,0.5)] hover:shadow-[0_0_30px_rgba(204,255,0,0.6)] hover:scale-110 transition-all duration-300"
          >
            <Plus className="w-8 h-8 text-black" />
          </Link>
        </div>

        <Link 
          href="/finance"
          className={cn(
            "flex flex-col items-center gap-1 transition-colors",
            esActivo('/finance') ? "text-primary" : "text-muted-foreground hover:text-foreground"
          )}
        >
          <PieChart className="w-6 h-6" strokeWidth={esActivo('/finance') ? 2.5 : 2} />
          <span className="text-[10px] font-medium">Finanzas</span>
        </Link>
      </div>
    </nav>
  )
}
