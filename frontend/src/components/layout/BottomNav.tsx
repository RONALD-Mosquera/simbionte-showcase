"use client"

import * as React from "react"
import { useState } from "react"
import { Home, Zap, PieChart, Settings, Plus, Receipt, PlusCircle, Calculator, ServerCog, Wallet } from "lucide-react"
import { cn } from "@/lib/utils"
import Link from "next/link"
import { usePathname, useRouter } from "next/navigation"
import { motion, AnimatePresence } from "framer-motion"

import { ManualZCloseModal } from "@/features/finance/components/ManualZCloseModal"
import { ManualBalanceModal } from "@/features/finance/components/ManualBalanceModal"
import { usePlaidIntegration } from "@/hooks/usePlaidIntegration"
import { isAdvisorPortalPath, isAuthOrCallbackPath, isBaselineOnboardingPath } from "@/lib/authRouting"
import { useAuthStore } from "@/stores/authStore"
import { resolveFeatureFlags } from "@/lib/featureFlags"

export function BottomNav() {
  const rutaActual = usePathname()

  if (isAuthOrCallbackPath(rutaActual) || isBaselineOnboardingPath(rutaActual) || isAdvisorPortalPath(rutaActual)) return null

  return <BottomNavContent rutaActual={rutaActual} />
}

function BottomNavContent({ rutaActual }: { rutaActual: string | null }) {
  const router = useRouter()
  
  const [isOpen, setIsOpen] = useState(false)
  
  // Modal states moved from finance page to global nav
  const [isZModalOpen, setIsZModalOpen] = useState(false)
  const [isBalanceModalOpen, setIsBalanceModalOpen] = useState(false)

  // Plaid Integration Headless Hook
  const user = useAuthStore((state) => state.user)
  const flags = resolveFeatureFlags(user)
  const { open: openPlaid, ready: isPlaidReady, isBankConnected } = usePlaidIntegration({ autoInit: false })

  const esActivo = (ruta: string) => rutaActual === ruta

  // Speed Dial Navigation Handlers
  const handleAction = (action: string) => {
      setIsOpen(false)
      if (action === 'scanner') router.push('/scanner')
      if (action === 'balance') setIsBalanceModalOpen(true)
      if (action === 'z_report') setIsZModalOpen(true)
      if (action === 'tpv' && flags.posIntegration) router.push('/connect-tpv')
      if (action === 'bank' && flags.openBanking) {
          if (isBankConnected) {
              router.push('/connect-bank')
          } else if (isPlaidReady && openPlaid) {
              openPlaid()
          } else {
              router.push('/connect-bank')
          }
      }
  }

  // Reverse order so stagger goes bottom-to-top visually as mapped
  const speedDialActions = [
      ...(flags.openBanking
        ? [{
            id: 'bank',
            label: isBankConnected ? 'Banco Vinculado' : 'Conectar Banco',
            icon: Wallet,
            color: isBankConnected ? 'text-emerald-400' : 'text-zinc-200',
            bg: isBankConnected ? 'bg-zinc-900 border-emerald-500/30 shadow-[0_0_15px_rgba(16,185,129,0.15)]' : 'bg-zinc-800 border-zinc-700'
          }]
        : []),
      ...(flags.posIntegration
        ? [{ id: 'tpv', label: 'Conectar TPV', icon: ServerCog, color: 'text-amber-400', bg: 'bg-amber-500/10 border-amber-500/20' }]
        : []),
      { id: 'z_report', label: 'Cierre Z Manual', icon: Calculator, color: 'text-violet-400', bg: 'bg-violet-500/10 border-violet-500/20' },
      { id: 'balance', label: 'Ingresar Saldo', icon: PlusCircle, color: 'text-emerald-400', bg: 'bg-emerald-500/10 border-emerald-500/20' },
      { id: 'scanner', label: 'Añadir Factura', icon: Receipt, color: 'text-sky-400', bg: 'bg-sky-500/10 border-sky-500/20' },
  ]

  return (
    <>
      <AnimatePresence>
          {isOpen && (
              <motion.div 
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: 0.2 }}
                  className="fixed inset-0 z-40 bg-black/60 backdrop-blur-sm"
                  onClick={() => setIsOpen(false)}
              />
          )}
      </AnimatePresence>

      <nav className="fixed bottom-0 z-50 w-full border-t border-white/5 bg-[#0a0a0a]/90 backdrop-blur-xl pb-safe pt-2">
        <div className="flex justify-between items-center h-16 px-6 max-w-md mx-auto relative z-50">
          
          <Link 
            href="/"
            className={cn(
              "flex flex-col items-center gap-1 transition-colors",
              esActivo('/') ? "text-primary" : "text-muted-foreground hover:text-foreground"
            )}
            onClick={() => setIsOpen(false)}
          >
            <Home className="w-6 h-6" strokeWidth={esActivo('/') ? 2.5 : 2} />
            <span className="text-[10px] font-medium">Inicio</span>
          </Link>
          
          <Link 
            href="/efficiency"
            className={cn(
              "relative flex flex-col items-center gap-1 transition-colors",
              esActivo('/efficiency') ? "text-primary" : "text-muted-foreground hover:text-foreground"
            )}
            onClick={() => setIsOpen(false)}
          >
            <div className="relative">
              <Zap className="w-6 h-6" strokeWidth={esActivo('/efficiency') ? 2.5 : 2} />
            </div>
            <span className="text-[10px] font-medium">Eficiencia</span>
          </Link>
          
          {/* Central Trigger Button Container */}
          <div className="relative -top-5 flex flex-col items-center">
            
            {/* Speed Dial Menu Items */}
            <AnimatePresence>
                {isOpen && (
                    <motion.div 
                        initial="hidden"
                        animate="visible"
                        exit="hidden"
                        className="absolute bottom-20 flex flex-col items-end gap-4 pointer-events-none w-max pr-1"
                    >
                        {speedDialActions.map((action, i) => {
                            const Icon = action.icon
                            return (
                                <motion.div
                                    key={action.id}
                                    variants={{
                                        hidden: { opacity: 0, y: 15, scale: 0.8 },
                                        visible: { 
                                            opacity: 1, 
                                            y: 0, 
                                            scale: 1,
                                            transition: { type: 'spring', bounce: 0.4, delay: (speedDialActions.length - 1 - i) * 0.05 }
                                        }
                                    }}
                                    className="pointer-events-auto flex items-center justify-end gap-3 cursor-pointer group hover:-translate-y-0.5 transition-transform"
                                    onClick={() => handleAction(action.id)}
                                >
                                    <span className="text-white/90 text-sm font-semibold tracking-wide bg-neutral-900 border border-white/5 px-3.5 py-2 rounded-full shadow-xl">
                                        {action.label}
                                    </span>
                                    {/* Botón Circular del Menú */}
                                    <div className={cn("w-12 h-12 rounded-full flex items-center justify-center border shadow-xl shrink-0", action.bg)}>
                                        <Icon className={cn("w-5 h-5", action.color)} />
                                    </div>
                                </motion.div>
                            )
                        })}
                    </motion.div>
                )}
            </AnimatePresence>

            {/* Bottom Nav Main Button (+) */}
            <button 
                onClick={() => setIsOpen(!isOpen)}
                className={cn(
                  "flex items-center justify-center w-14 h-14 rounded-full shadow-xl transition-all z-50 relative focus:outline-none shrink-0",
                  isOpen 
                    ? "bg-neutral-800 border border-white/5 text-white" 
                    : "bg-gradient-to-r from-primary to-indigo-600 shadow-neon-purple cursor-pointer"
                )}
            >
                <motion.div animate={{ rotate: isOpen ? 135 : 0 }} transition={{ type: 'spring', bounce: 0.5, duration: 0.5 }}>
                    <Plus className={cn("w-8 h-8", isOpen ? "text-white" : "text-black")} />
                </motion.div>
            </button>
          </div>

          <Link 
            href="/finance"
            className={cn(
              "flex flex-col items-center gap-1 transition-colors",
              esActivo('/finance') ? "text-primary" : "text-muted-foreground hover:text-foreground"
            )}
            onClick={() => setIsOpen(false)}
          >
            <PieChart className="w-6 h-6" strokeWidth={esActivo('/finance') ? 2.5 : 2} />
            <span className="text-[10px] font-medium">Finanzas</span>
          </Link>
          
          <Link 
            href="/config" 
            className={cn(
              "flex flex-col items-center gap-1 transition-colors",
              rutaActual === '/config' ? "text-primary" : "text-muted-foreground hover:text-white"
            )}
            onClick={() => setIsOpen(false)}
          >
            <Settings className="w-5 h-5" />
            <span className="text-[10px] font-medium">Ajustes</span>
          </Link>
        </div>
      </nav>

      {/* Global Modals */}
      <ManualZCloseModal 
        isOpen={isZModalOpen} 
        onClose={() => setIsZModalOpen(false)} 
      />
      <ManualBalanceModal 
        isOpen={isBalanceModalOpen}
        onClose={() => setIsBalanceModalOpen(false)}
      />
    </>
  )
}
