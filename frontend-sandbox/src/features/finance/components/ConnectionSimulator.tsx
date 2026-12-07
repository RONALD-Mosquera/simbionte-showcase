"use client"

import { Loader2, ShieldCheck } from "lucide-react"
import { useEffect, useState } from "react"

// Componente de progreso simple ya que no lo tenemos en la librería UI aún
function ProgresoSimple({ valor }: { valor: number }) {
  return (
    <div className="h-2 w-full bg-secondary rounded-full overflow-hidden">
      <div 
        className="h-full bg-primary transition-all duration-300 ease-out"
        style={{ width: `${valor}%` }} 
      />
    </div>
  )
}

interface PropiedadesSimuladorConexion {
  alCompletar: () => void;
}

const PASOS = [
  { texto: "Estableciendo conexión segura...", icono: ShieldCheck },
  { texto: "Verificando credenciales...", icono: Loader2 },
  { texto: "Descargando transacciones (últimos 90 días)...", icono: Loader2 },
  { texto: "Categorizando movimientos con IA...", icono: Loader2 },
  { texto: "Aplicando filtro Anti-HERMES...", icono: ShieldCheck },
]

export function ConnectionSimulator({ alCompletar }: PropiedadesSimuladorConexion) {
  const [progreso, setProgreso] = useState(0)

  const indicePaso = progreso >= 80 ? 4 : progreso >= 60 ? 3 : progreso >= 40 ? 2 : progreso >= 20 ? 1 : 0

  useEffect(() => {
    const intervalo = setInterval(() => {
      setProgreso(prev => {
        if (prev >= 100) {
            clearInterval(intervalo)
            return 100
        }
        return prev + 2
      })
    }, 100)
    
    return () => clearInterval(intervalo)
  }, [])

  useEffect(() => {
    if (progreso >= 100) {
      const timer = setTimeout(alCompletar, 1000)
      return () => clearTimeout(timer)
    }
  }, [progreso, alCompletar])

  const IconoActual = PASOS[indicePaso].icono

  return (
    <div className="flex flex-col items-center justify-center p-8 space-y-6 text-center">
       <div className="relative">
         <div className="absolute inset-0 bg-primary/20 blur-xl rounded-full"></div>
         <IconoActual className="w-16 h-16 text-primary relative z-10 animate-pulse" />
       </div>
       
       <div className="space-y-2 w-full max-w-xs">
          <h3 className="text-lg font-bold animate-pulse">{PASOS[indicePaso].texto}</h3>
          <ProgresoSimple valor={progreso} />
          <p className="text-xs text-muted-foreground text-right">{progreso}%</p>
       </div>
    </div>
  )
}
