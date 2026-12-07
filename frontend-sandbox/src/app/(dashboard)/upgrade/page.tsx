"use client"

import { Zap, Bot, FileSpreadsheet, HeadphonesIcon, Rocket } from "lucide-react"
import { Button } from "@/components/ui/button"

const SALES_REP_STORAGE_KEY = "simbionte_sales_rep_code"
const SALES_REP_CODE_RE = /^[A-Za-z0-9_-]{1,64}$/

function getRegisterUrl(): string {
  const baseUrl = "https://app.simbionte.net/register"
  if (typeof window === "undefined") return baseUrl
  try {
    const code = window.sessionStorage.getItem(SALES_REP_STORAGE_KEY)?.trim() || ""
    if (SALES_REP_CODE_RE.test(code)) {
      return `${baseUrl}?rep=${encodeURIComponent(code)}`
    }
  } catch {
    return baseUrl
  }
  return baseUrl
}

export default function UpgradePage() {
  const features = [
    {
      icon: <FileSpreadsheet className="w-5 h-5 text-[#ccff00]" />,
      title: "Análisis Financiero sin Límites",
      desc: "Exportaciones CSV ilimitadas y dashboards financieros avanzados."
    },
    {
      icon: <Bot className="w-5 h-5 text-purple-400" />,
      title: "CFO IA 24/7",
      desc: "Tu propio experto financiero analizando tus gastos e ingresos en tiempo real."
    },
    {
      icon: <HeadphonesIcon className="w-5 h-5 text-emerald-400" />,
      title: "Soporte Prioritario VIP",
      desc: "Atención directa por WhatsApp con ejecutivos especializados."
    }
  ]

  return (
    <div className="min-h-screen bg-zinc-950 flex flex-col pt-12 pb-24 relative overflow-hidden px-6">
      {/* Background glow effects */}
      <div className="absolute top-1/4 -right-20 w-72 h-72 bg-purple-600/30 rounded-full blur-[120px] pointer-events-none" />
      <div className="absolute bottom-1/4 -left-20 w-72 h-72 bg-[#ccff00]/20 rounded-full blur-[120px] pointer-events-none" />
      
      {/* Container */}
      <div className="max-w-lg w-full mx-auto relative z-10 flex flex-col items-center">
        
        {/* Header */}
        <div className="inline-flex items-center justify-center p-3 rounded-full bg-zinc-900 border border-white/5 mb-6 shadow-[0_0_30px_rgba(204,255,0,0.15)]">
          <Zap className="w-8 h-8 text-[#ccff00]" />
        </div>
        
        <h1 className="text-3xl md:text-4xl font-extrabold text-transparent bg-clip-text bg-gradient-to-br from-white to-white/60 text-center mb-6 leading-tight">
          Desbloquea el Poder Total de la IA para tu Restaurante.
        </h1>
        
        <p className="text-muted-foreground text-center mb-10 text-sm md:text-base max-w-sm">
          Únete al 1% de los restaurantes que dominan sus finanzas y crecen con automatización inteligente.
        </p>

        {/* Feature List */}
        <div className="w-full flex flex-col gap-4 mb-10">
          {features.map((item, index) => (
            <div key={index} className="flex items-center p-4 rounded-2xl bg-white/5 border border-white/5 hover:bg-white/10 transition-colors group">
              <div className="mr-4 p-2.5 rounded-xl bg-black/50 border border-white/5 group-hover:scale-110 transition-transform">
                {item.icon}
              </div>
              <div className="flex flex-col">
                <h3 className="text-white font-bold text-[15px]">{item.title}</h3>
                <p className="text-muted-foreground text-[13px]">{item.desc}</p>
              </div>
            </div>
          ))}
        </div>

        {/* Global CTA */}
        <div className="w-full relative group">
          <div className="absolute inset-0 bg-gradient-to-r from-[#ccff00] to-emerald-400 blur-xl opacity-40 rounded-full group-hover:opacity-60 transition-opacity duration-500 animate-pulse" />
          <Button 
            onClick={() => {
              window.location.href = getRegisterUrl()
            }} 
            className="relative w-full h-14 bg-gradient-to-r from-[#ccff00] to-emerald-500 hover:from-[#b3e600] hover:to-emerald-600 text-zinc-950 text-base font-extrabold rounded-full uppercase tracking-wide flex items-center justify-center gap-3 transition-transform hover:scale-[1.02]"
          >
            <Rocket className="w-5 h-5 fill-zinc-950" />
            ACTUALIZAR A PRO
          </Button>
        </div>
        <p className="text-center text-zinc-600 text-[11px] mt-4 font-medium uppercase tracking-wider">Pago seguro vía Lemon Squeezy</p>
      </div>
    </div>
  )
}
