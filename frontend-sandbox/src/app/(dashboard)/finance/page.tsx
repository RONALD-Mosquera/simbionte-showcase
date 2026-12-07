"use client"

import { useEffect, useState } from "react"
import { CashFlowChart } from '@/features/finance/components/CashFlowChart'
import { AntiHermesWidget } from '@/features/finance/components/AntiHermesWidget'
import { ActiveIntegrations } from "@/features/finance/components/ActiveIntegrations"
import { ArrowLeft, Wallet, FileText, Loader2, Calculator } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useRouter } from 'next/navigation'
import { ProModal } from "@/components/ui/pro-modal"

interface Integration {
  id: string;
  name: string;
  status: string;
  lastSync: string;
}

interface CashflowItem {
  date: string;
  balance: number;
  income: number;
  expense: number;
}

interface RiskyMovement {
  id: number;
  description: string;
  amount: number;
  riskLevel: string;
}

interface FinanceMetrics {
  current_balance: number;
  fiscal_health_score: number;
  active_integrations: Integration[];
  cashflow_history: CashflowItem[];
  risky_movements: RiskyMovement[];
}

const MOCK_METRICS: FinanceMetrics = {
  current_balance: 14500.50,
  fiscal_health_score: 92,
  active_integrations: [ { id: '1', name: 'Square', status: 'active', lastSync: 'Hace 5 min' }, { id: '2', name: 'Stripe', status: 'active', lastSync: 'Hace 1 hora' } ],
  cashflow_history: [ 
      { date: 'Lun', balance: 12000, income: 1200, expense: 400 }, 
      { date: 'Mar', balance: 13200, income: 1800, expense: 600 }, 
      { date: 'Mie', balance: 14500, income: 2100, expense: 800 }, 
      { date: 'Jue', balance: 15500, income: 1500, expense: 500 }, 
      { date: 'Vie', balance: 17500, income: 3200, expense: 1200 }, 
      { date: 'Sab', balance: 20500, income: 4500, expense: 1500 }, 
      { date: 'Dom', balance: 23200, income: 3800, expense: 1100 } 
  ],
  risky_movements: [ { id: 1, description: 'Pago duplicado detectado al proveedor Bebidas SA', amount: 450.00, riskLevel: 'high' } ]
};

export default function FinancePage() {
  const router = useRouter()
  const [loading, setLoading] = useState(true)
  const [metrics, setMetrics] = useState<FinanceMetrics | null>(null)
  const [isProModalOpen, setIsProModalOpen] = useState(false)

  useEffect(() => {
    const timer = setTimeout(() => {
        setMetrics(MOCK_METRICS)
        setLoading(false)
    }, 800)
    return () => clearTimeout(timer)
  }, [])

  return (
    <div className="container mx-auto p-4 md:p-6 space-y-8 max-w-6xl">
      {/* Header */}
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <Button 
            variant="ghost" 
            size="icon" 
            className="rounded-full"
            onClick={() => router.push('/demo')}
          >
            <ArrowLeft className="h-6 w-6" />
          </Button>
          <div>
            <h1 className="text-3xl font-bold tracking-tight bg-gradient-to-r from-violet-400 to-violet-200 bg-clip-text text-transparent">
              Gestión Financiera
            </h1>
            <p className="text-muted-foreground mt-1">
              Control de tesorería y salud fiscal (Anti-HERMES).
            </p>
          </div>
        </div>
        <div className="flex gap-2">
            <Button onClick={() => router.push('/upgrade')} className="bg-white/5 hover:bg-white/10 text-white border border-white/10 gap-2 h-9 px-4 text-xs">
                <FileText className="w-3.5 h-3.5" />
                <span className="hidden sm:inline font-medium">Historial Facturas</span>
            </Button>
            <Button onClick={() => router.push('/upgrade')} className="bg-violet-600 hover:bg-violet-700 text-white gap-2 h-9 px-4 text-xs font-bold shadow-lg shadow-violet-900/20">
                <Calculator className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">Cierre Z Manual</span>
                <span className="sm:hidden">Z</span>
            </Button>
            <Button onClick={() => router.push('/upgrade')} className="bg-white/10 hover:bg-white/20 text-white border border-white/10 gap-2 h-9 px-4 text-xs">
                <Wallet className="w-3.5 h-3.5" />
                <span className="hidden sm:inline font-medium">Conectar Banco</span>
                <span className="sm:hidden">+</span>
            </Button>
        </div>
      </div>

      {loading ? (
        <div className="flex h-64 items-center justify-center">
             <Loader2 className="animate-spin text-violet-500 w-10 h-10" />
        </div>
      ) : (
        <div className="space-y-8">
            {/* Active Integrations Section */}
            {Boolean(metrics?.active_integrations && metrics.active_integrations.length > 0) && (
                <div className="animate-in fade-in slide-in-from-top-4 duration-500">
                    <ActiveIntegrations integrations={metrics?.active_integrations} />
                </div>
            )}

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                {/* Main Chart: Cashflow */}
                <div className="lg:col-span-2">
                <CashFlowChart 
                    data={metrics?.cashflow_history} 
                    currentBalance={metrics?.current_balance} 
                />
                </div>

                {/* Right Sidebar: Anti-HERMES */}
                <div className="lg:col-span-1">
                <AntiHermesWidget 
                    healthScore={metrics?.fiscal_health_score} 
                    riskyMovements={metrics?.risky_movements} 
                />
                </div>
            </div>
        </div>
      )}

      <ProModal 
        isOpen={isProModalOpen} 
        onClose={() => setIsProModalOpen(false)} 
      />
    </div>
  )
}
