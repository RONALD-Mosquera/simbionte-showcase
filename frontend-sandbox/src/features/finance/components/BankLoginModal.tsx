"use client"

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Card } from "@/components/ui/card"
import { Lock, Eye, EyeOff, Building2 } from "lucide-react"

interface PropiedadesModalLoginBanco {
  nombreBanco: string;
  alLoguear: () => void;
  alCancelar: () => void;
}

export function BankLoginModal({ nombreBanco, alLoguear, alCancelar }: PropiedadesModalLoginBanco) {
  const [mostrarPassword, setMostrarPassword] = useState(false)
  const [cargando, setCargando] = useState(false)

  const manejarLogin = (e: React.FormEvent) => {
    e.preventDefault()
    setCargando(true)
    setTimeout(() => {
        alLoguear()
    }, 1500) // Retraso de red falso
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm p-4">
      <Card className="w-full max-w-sm p-6 space-y-6 bg-[#1a1a1a] border-white/5 relative">
        <div className="text-center space-y-2">
            <div className="mx-auto w-12 h-12 bg-primary/20 rounded-full flex items-center justify-center">
                <Building2 className="w-6 h-6 text-primary" />
            </div>
            <h2 className="text-xl font-bold">Conectar con {nombreBanco}</h2>
            <p className="text-sm text-muted-foreground">Ingresa tus credenciales de banca online</p>
        </div>

        <form onSubmit={manejarLogin} className="space-y-4">
            <div className="space-y-2">
                <label className="text-xs font-medium text-muted-foreground ml-1">Usuario / DNI</label>
                <Input placeholder="12345678A" required className="bg-black/20" />
            </div>
            
            <div className="space-y-2">
                <label className="text-xs font-medium text-muted-foreground ml-1">Contraseña</label>
                <div className="relative">
                    <Input 
                        type={mostrarPassword ? "text" : "password"} 
                        placeholder="••••••••" 
                        required 
                        className="bg-black/20 pr-10" 
                    />
                    <button 
                        type="button"
                        onClick={() => setMostrarPassword(!mostrarPassword)}
                        className="absolute right-3 top-2.5 text-muted-foreground hover:text-white"
                    >
                        {mostrarPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                </div>
            </div>

            <div className="flex items-center gap-2 text-[10px] text-muted-foreground bg-blue-500/5 p-2 rounded border border-blue-500/10">
                <Lock className="w-3 h-3 text-blue-400" />
                <span>Sus credenciales están encriptadas y Simbionte nunca las almacena.</span>
            </div>

            <div className="flex gap-3 pt-2">
                <Button type="button" variant="ghost" className="flex-1" onClick={alCancelar}>Cancelar</Button>
                <Button type="submit" className="flex-1" disabled={cargando}>
                    {cargando ? "Validando..." : "Entrar"}
                </Button>
            </div>
        </form>
      </Card>
    </div>
  )
}
