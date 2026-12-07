"use client"

import { useState } from "react"
import { useRouter } from "next/navigation"
import { TpvGrid } from "@/features/finance/components/TpvGrid"
import { BankLoginModal } from "@/features/finance/components/BankLoginModal"
import { ConnectionSimulator } from "@/features/finance/components/ConnectionSimulator"
import { Button } from "@/components/ui/button"
import { ArrowLeft, Calculator } from "lucide-react"
import { ManualZCloseModal } from "@/features/finance/components/ManualZCloseModal"

export default function ConnectTpvPage() {
  const router = useRouter()
  const [paso, setPaso] = useState<'grid' | 'login' | 'connecting' | 'success'>('grid')
  const [tpvSeleccionado, setTpvSeleccionado] = useState<string | null>(null)
  const [isZModalOpen, setIsZModalOpen] = useState(false)

  const manejarSeleccionTpv = (idTpv: string) => {
    setTpvSeleccionado(idTpv)
    setPaso('login')
  }

  const manejarLoginExitoso = () => {
    setPaso('connecting')
  }

  const manejarConexionCompletada = () => {
    setPaso('success')
    setTimeout(() => {
        router.push('/demo')
    }, 2000)
  }

  return (
    <div className="min-h-screen bg-background p-6 flex flex-col">
      <header className="mb-8 flex items-center gap-4">
        <Button variant="ghost" size="icon" onClick={() => router.push('/demo')}>
            <ArrowLeft className="w-5 h-5" />
        </Button>
        <div>
            <h1 className="text-xl font-bold">Añadir TPV</h1>
            <p className="text-sm text-muted-foreground">Conecta tu proveedor de cobros</p>
        </div>
      </header>
      
      <main className="flex-1">
        {paso === 'grid' && (
            <div className="space-y-6">
                 <div className="relative">
                    <input 
                        type="search" 
                        placeholder="Buscar proveedor..." 
                        className="w-full bg-secondary/50 border-none rounded-xl px-4 py-3 text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                    />
                 </div>
                 <h2 className="text-sm font-bold text-muted-foreground uppercase tracking-wider">Proveedores Comunes</h2>
                 <TpvGrid alSeleccionar={manejarSeleccionTpv} />

                  <div className="pt-8 border-t border-white/5 flex flex-col items-center gap-4 text-center">
                    <p className="text-zinc-400 text-sm italic">¿No ves tu proveedor de TPV?</p>
                    <Button 
                      onClick={() => setIsZModalOpen(true)} 
                      variant="outline" 
                      className="border-violet-500/30 bg-violet-500/5 hover:bg-violet-500/10 text-violet-300 gap-2 h-11 px-6 rounded-xl"
                    >
                      <Calculator className="w-4 h-4" />
                      Añadir Cierre Z Manual
                    </Button>
                  </div>
             </div>
        )}

        {paso === 'login' && tpvSeleccionado && (
            <BankLoginModal 
                nombreBanco={tpvSeleccionado.toUpperCase()} 
                alLoguear={manejarLoginExitoso}
                alCancelar={() => setPaso('grid')}
            />
        )}

        {paso === 'connecting' && (
            <ConnectionSimulator alCompletar={manejarConexionCompletada} />
        )}
        
        {paso === 'success' && (
            <div className="flex flex-col items-center justify-center h-full space-y-4 animate-in fade-in zoom-in duration-500">
                <div className="w-20 h-20 bg-emerald-500/20 rounded-full flex items-center justify-center">
                    <div className="w-10 h-10 bg-emerald-500 rounded-full animate-bounce"></div>
                </div>
                <h2 className="text-2xl font-bold text-emerald-400">¡TPV Conectado!</h2>
                <p className="text-muted-foreground text-center">Sincronizando tickets de venta.</p>
            </div>
        )}
      </main>

      <ManualZCloseModal 
        isOpen={isZModalOpen} 
        onClose={() => setIsZModalOpen(false)} 
      />
    </div>
  )
}
