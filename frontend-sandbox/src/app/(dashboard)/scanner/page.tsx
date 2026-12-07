"use client"

import { Lock } from "lucide-react"
import { Button } from "@/components/ui/button"
import Link from "next/link"

export default function ScannerPage() {
  return (
    <div className="container mx-auto p-4 md:p-6 pb-24 h-screen flex flex-col relative overflow-hidden bg-zinc-950">
        {/* Blurred decorative background elements */}
        <div className="absolute top-1/4 left-1/4 w-96 h-96 bg-purple-600/20 rounded-full blur-[100px] pointer-events-none" />
        <div className="absolute bottom-1/4 right-1/4 w-96 h-96 bg-emerald-600/20 rounded-full blur-[100px] pointer-events-none" />
        
        <header className="mb-6 relative z-10">
            <h1 className="text-2xl font-bold">Escáner IA</h1>
            <p className="text-sm text-muted-foreground">Digitaliza facturas y cierres de caja al instante</p>
        </header>
        
        <div className="flex-1 flex flex-col items-center justify-center relative z-10 text-center px-4">
             <div className="bg-zinc-900/50 backdrop-blur-xl border border-white/10 rounded-3xl p-8 max-w-sm w-full shadow-[0_0_50px_rgba(168,85,247,0.1)] flex flex-col items-center relative overflow-hidden">
                 
                 {/* Internal glow */}
                 <div className="absolute top-0 inset-x-0 h-px bg-gradient-to-r from-transparent via-purple-500/50 to-transparent" />
                 
                 <div className="relative mb-6 group">
                     <div className="absolute inset-0 bg-purple-500/30 blur-xl rounded-full transition-all group-hover:bg-purple-500/40" />
                     <Lock className="w-20 h-20 text-purple-400 drop-shadow-[0_0_15px_rgba(168,85,247,0.8)] relative z-10 transition-transform group-hover:scale-105" strokeWidth={1.5} />
                 </div>
                 
                 <h2 className="text-2xl font-bold tracking-tight text-white mb-3">
                    Procesa en 2 segundos
                 </h2>
                 <p className="text-muted-foreground text-[15px] mb-8 leading-relaxed">
                     Desbloquea <span className="text-transparent bg-clip-text bg-gradient-to-r from-purple-400 to-emerald-400 font-semibold">Simbionte PRO</span> para conectar tus datos reales y activar la IA.
                 </p>
                 <Link href="/upgrade" className="w-full">
                    <Button className="w-full bg-gradient-to-r from-purple-600 to-emerald-600 hover:from-purple-500 hover:to-emerald-500 text-white font-bold h-12 rounded-xl shadow-[0_0_20px_rgba(168,85,247,0.3)] transition-all hover:scale-[1.02] border-0">
                        Ver Planes
                    </Button>
                 </Link>
             </div>
        </div>
    </div>
  )
}
