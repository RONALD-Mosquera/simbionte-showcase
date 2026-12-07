"use client"

import { useState, useMemo, useEffect, useCallback } from "react"
import { ArrowLeft, Search, Filter, Receipt, Wallet, Calculator, Building, ServerCog, Check, AlertTriangle, ChevronDown, Calendar, ArrowRightLeft, Sparkles, FileDown, Lock } from "lucide-react"
import { api, BillingApiError } from '@/services/apiGateway';
import { useAuthStore } from '@/stores/authStore';
import { useChatStore } from '@/store/chatStore';
import { resolveFeatureFlags } from '@/lib/featureFlags';
import { toast } from 'sonner';
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { LedgerHistorySkeleton } from "@/components/ui"
import { cn } from "@/lib/utils"
import Link from "next/link"

import {
  BankTransaction,
  Invoice,
  LedgerOperation,
  ManualCashBalanceEntry,
  ManualZCloseEntry,
  OperationStatus,
  OperationType,
  PaymentStatus,
} from '@/services/api';

function mapInvoiceToOperation(inv: Invoice): LedgerOperation {
  const parsedAmount = inv.total_amount !== null && inv.total_amount !== undefined
    ? Number(inv.total_amount)
    : Number.NaN;
  const amount = Number.isFinite(parsedAmount) ? -Math.abs(parsedAmount) : undefined;

  let status: OperationStatus = 'COMPLETED';
  if (inv.status === 'PENDING_OCR' || inv.status === 'PROCESSING') {
    status = 'PENDING';
  } else if (inv.status === 'ERROR') {
    status = 'ERROR';
  }

  const extractedItems =
    Array.isArray(inv.line_items) && inv.line_items.length > 0
      ? inv.line_items.map((item) => {
          const qty = Number(item.quantity);
          const safeQty = Number.isFinite(qty) && qty > 0 ? qty : 1;
          const unitPrice = Number(item.unit_price);
          const totalPrice = Number(item.total_price);
          const price = Number.isFinite(unitPrice)
            ? unitPrice
            : Number.isFinite(totalPrice)
            ? totalPrice / safeQty
            : 0;
          return {
            name: item.product_name,
            quantity: safeQty,
            price,
          };
        })
      : undefined;

  return {
    id: `inv-${inv.id}`,
    type: 'invoice',
    title: inv.supplier || inv.supplier_name || 'Proveedor sin especificar',
    description: inv.invoice_number
      ? `Factura #${inv.invoice_number}`
      : inv.source
      ? `Origen: ${inv.source}`
      : 'Factura',
    amount,
    date: inv.date || inv.issue_date || inv.created_at || new Date().toISOString(),
    status,
    paymentStatus: 'N/A',
    dueDate: inv.due_date || undefined,
    extractedItems,
  };
}

function mapBankTxToOperation(tx: BankTransaction): LedgerOperation {
  const parsedAmount = Number(tx.amount);
  return {
    id: `bank-${tx.id}`,
    type: 'bank_transaction',
    title: tx.merchant_name || tx.name,
    description: tx.merchant_name && tx.name !== tx.merchant_name ? tx.name : 'Movimiento Bancario',
    amount: Number.isFinite(parsedAmount) ? parsedAmount : undefined,
    date: tx.date,
    status: tx.pending ? 'PENDING' : 'COMPLETED',
    paymentStatus: 'N/A',
  };
}

function mapManualZCloseToOperation(entry: ManualZCloseEntry): LedgerOperation {
  const parsedTotal = Number(entry.total_sales);
  const parsedExpenses = Number(entry.other_expenses);
  const cash = Number(entry.cash_amount);
  const card = Number(entry.card_amount);
  const transfer = Number(entry.transfer_amount);
  const breakdown: string[] = [];
  if (Number.isFinite(cash) && cash > 0) breakdown.push(`Efectivo ${cash.toFixed(2)} €`);
  if (Number.isFinite(card) && card > 0) breakdown.push(`Tarjeta ${card.toFixed(2)} €`);
  if (Number.isFinite(transfer) && transfer > 0) breakdown.push(`Transferencia ${transfer.toFixed(2)} €`);
  if (Number.isFinite(parsedExpenses) && parsedExpenses > 0) breakdown.push(`Salidas -${parsedExpenses.toFixed(2)} €`);

  return {
    id: `zclose-${entry.id}`,
    type: 'z_report',
    title: `Cierre Z Manual · ${entry.close_date}`,
    description: entry.notes?.trim() || breakdown.join(' · ') || 'Registro manual diario (no fiscal AEAT)',
    amount: Number.isFinite(parsedTotal) ? parsedTotal : undefined,
    date: entry.created_at || entry.close_date,
    status: 'COMPLETED',
    paymentStatus: 'N/A',
  };
}

function mapManualBalanceToOperation(entry: ManualCashBalanceEntry): LedgerOperation {
  const parsedTotal = Number(entry.total_balance);
  return {
    id: `balance-${entry.id}`,
    type: 'balance',
    title: `Arqueo / Saldo Manual`,
    description: entry.notes?.trim() || 'Actualización manual de caja y bancos (no fiscal)',
    amount: Number.isFinite(parsedTotal) ? parsedTotal : undefined,
    date: entry.recorded_at || entry.created_at,
    status: 'COMPLETED',
    paymentStatus: 'N/A',
  };
}

export default function HistoryPage() {
  const user = useAuthStore((state) => state.user)
  const flags = resolveFeatureFlags(user)
  const isOnTrial = user?.subscription_status === 'ON_TRIAL'
  const openWithPrompt = useChatStore((state) => state.openWithPrompt)
  const [exportingCsv, setExportingCsv] = useState(false)
  const [search, setSearch] = useState('')
  const [activeFilter, setActiveFilter] = useState<'ALL' | 'INVOICES' | 'Z_REPORTS' | 'PENDING_PAYMENT' | 'AI_ALERTS' | 'BANKS'>('ALL')
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  
  const [operations, setOperations] = useState<LedgerOperation[]>([])
  const [bankingData, setBankingData] = useState<BankTransaction[]>([])

  const loadOperations = useCallback(async () => {
    try {
      const [invoicesRes, zClosesRes, balancesRes, bankRes] = await Promise.allSettled([
        api.getInvoices(),
        api.getManualZCloses(),
        api.getManualBalances(),
        flags.openBanking ? api.getBankingTransactions() : Promise.resolve<BankTransaction[]>([]),
      ])

      const invoices =
        invoicesRes.status === 'fulfilled' && Array.isArray(invoicesRes.value)
          ? invoicesRes.value
          : []
      const manualZCloses =
        zClosesRes.status === 'fulfilled' && Array.isArray(zClosesRes.value)
          ? zClosesRes.value
          : []
      const manualBalances =
        balancesRes.status === 'fulfilled' && Array.isArray(balancesRes.value)
          ? balancesRes.value
          : []
      const transactions =
        bankRes.status === 'fulfilled' && Array.isArray(bankRes.value)
          ? bankRes.value
          : []

      setBankingData(transactions)

      const merged = [
        ...invoices.map(mapInvoiceToOperation),
        ...manualZCloses.map(mapManualZCloseToOperation),
        ...manualBalances.map(mapManualBalanceToOperation),
        ...transactions.map(mapBankTxToOperation),
      ].sort((a, b) => {
        const timeA = Date.parse(a.date)
        const timeB = Date.parse(b.date)
        return (Number.isNaN(timeB) ? 0 : timeB) - (Number.isNaN(timeA) ? 0 : timeA)
      })

      setOperations(merged)
    } catch {
      setOperations([])
    } finally {
      setLoading(false)
    }
  }, [flags.openBanking])

  useEffect(() => {
    void loadOperations()
    const handleUpdate = () => {
      setLoading(true)
      void loadOperations()
    }
    window.addEventListener('balanceUpdated', handleUpdate)
    return () => window.removeEventListener('balanceUpdated', handleUpdate)
  }, [loadOperations])

  // Config Maps
  const typeConfig: Record<OperationType, { icon: React.ComponentType<{ className?: string }>; color: string; bg: string; label: string }> = {
    invoice: { icon: Receipt, color: 'text-cyan-400', bg: 'bg-cyan-500/10 border-cyan-500/20', label: 'Factura' },
    balance: { icon: Wallet, color: 'text-emerald-400', bg: 'bg-emerald-500/10 border-emerald-500/20', label: 'Saldo Manual' },
    z_report: { icon: Calculator, color: 'text-violet-400', bg: 'bg-violet-500/10 border-violet-500/20', label: 'Cierre Z' },
    bank_sync: { icon: Building, color: 'text-zinc-200', bg: 'bg-zinc-500/10 border-zinc-500/20', label: 'Banco' },
    pos_sync: { icon: ServerCog, color: 'text-amber-400', bg: 'bg-amber-500/10 border-amber-500/20', label: 'TPV' },
    bank_transaction: { icon: ArrowRightLeft, color: 'text-zinc-200', bg: 'bg-zinc-500/10 border-zinc-500/20', label: 'Transacción' },
  }

  const paymentConfig: Record<PaymentStatus, { color: string; bg: string; label: string }> = {
    PAID: { color: 'text-emerald-400', bg: 'bg-emerald-500/10 border-emerald-500/20', label: 'Pagada' },
    PENDING_PAYMENT: { color: 'text-amber-400', bg: 'bg-amber-500/10 border-amber-500/20', label: 'Por Pagar' },
    OVERDUE: { color: 'text-red-400', bg: 'bg-red-500/10 border-red-500/20', label: 'Vencida' },
    'N/A': { color: 'hidden', bg: 'hidden', label: '' }
  }

  // Filtering Logic
  // Normalizando movimientos
  const bankingOperations: LedgerOperation[] = useMemo(() => {
      if (activeFilter !== 'BANKS') return []

      return bankingData.map(mapBankTxToOperation)
  }, [bankingData, activeFilter])

  // Filtering Logic
  const filteredOperations = useMemo(() => {
    if (activeFilter === 'BANKS') {
        return bankingOperations.filter(op => {
            const textMatch = op.title.toLowerCase().includes(search.toLowerCase()) || 
                              (op.description?.toLowerCase().includes(search.toLowerCase()) ?? false)
            return textMatch
        })
    }

    return operations.filter(op => {
      // Free Text Search
      const textMatch = op.title.toLowerCase().includes(search.toLowerCase()) || 
                        (op.description?.toLowerCase().includes(search.toLowerCase()) ?? false)
      
      if (!textMatch) return false

      // Pill Filters
      switch (activeFilter) {
          case 'INVOICES': return op.type === 'invoice'
          case 'Z_REPORTS': return op.type === 'z_report'
          case 'PENDING_PAYMENT': return op.paymentStatus === 'PENDING_PAYMENT' || op.paymentStatus === 'OVERDUE'
          case 'AI_ALERTS': return op.aiWarnings && op.aiWarnings.length > 0
          default: return true
      }
    })
  }, [search, activeFilter, bankingOperations, operations])

  const formatCurrency = (amount?: number) => {
    if (amount === undefined) return '-'
    const isNegative = amount < 0
    return <span className={isNegative ? 'text-zinc-300' : 'text-emerald-400'}>
        {isNegative ? '-' : '+'}{Math.abs(amount).toFixed(2)} €
    </span>
  }

  const handleExportInvoicesCsv = async () => {
    if (exportingCsv) return
    setExportingCsv(true)
    try {
      await api.exportReconciledInvoicesCsv()
      toast.success('Facturas conciliadas exportadas en CSV')
    } catch (error: unknown) {
      if (error instanceof BillingApiError && error.code === 'trial_export_locked') {
        return
      }
      toast.error(error instanceof Error ? error.message : 'No se pudo exportar el CSV de facturas.')
    } finally {
      setExportingCsv(false)
    }
  }

  return (
    <div className="container mx-auto py-2 sm:p-4 md:p-6 pb-24 space-y-8 max-w-5xl">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div className="flex flex-col gap-2">
          <Link href="/finance" className="text-muted-foreground hover:text-white flex items-center text-sm w-fit transition-colors mb-2">
              <ArrowLeft className="w-4 h-4 mr-1" /> Volver a Finanzas
          </Link>
          <div>
              <h1 className="text-2xl md:text-3xl font-bold tracking-tight bg-gradient-to-r from-violet-400 to-violet-200 bg-clip-text text-transparent">
                Historial de Operaciones
              </h1>
              <p className="text-muted-foreground mt-1">
                Registro unificado (Ledger). Analizado en tiempo real por IA.
              </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={exportingCsv}
            onClick={() => void handleExportInvoicesCsv()}
            className="border-white/15 bg-white/5 hover:bg-white/10 text-zinc-200 hover:text-white gap-1.5"
          >
            {isOnTrial ? <Lock className="w-3.5 h-3.5 text-amber-400" /> : <FileDown className="w-3.5 h-3.5 text-cyan-400" />}
            Exportar Facturas CSV
          </Button>
          {flags.cfoChat && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() =>
                openWithPrompt(
                  'Resume mis últimas facturas de proveedores, movimientos bancarios e incidencias detectadas en el ledger.',
                  { domain: 'invoices' }
                )
              }
              className="border-violet-500/30 bg-violet-500/10 hover:bg-violet-500/20 text-violet-200 hover:text-white gap-1.5"
            >
              <Sparkles className="w-3.5 h-3.5 text-[#00FF66]" />
              Consultar al CFO IA
            </Button>
          )}
        </div>
      </div>

      {/* Control Panel (Search & Fast Pills) */}
      <div className="space-y-4 bg-white/5 border border-white/5 rounded-xl p-4">
        {/* Search */}
        <div className="relative">
             <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
             <input 
                type="text" 
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Buscar por concepto, proveedor o referencia..." 
                className="w-full bg-[#0a0a0a] border border-white/5 rounded-lg pl-9 pr-4 py-2.5 text-sm focus:outline-none focus:border-violet-500/50 transition-colors"
             />
        </div>

        {/* Filter Pills */}
        <div className="flex flex-wrap gap-2 pt-2">
            <Button variant="ghost" size="sm" onClick={() => setActiveFilter('ALL')} className={cn("rounded-full border", activeFilter === 'ALL' ? "bg-white/10 text-white border-white/20" : "border-transparent text-muted-foreground")}>Todas</Button>
            <Button variant="ghost" size="sm" onClick={() => setActiveFilter('INVOICES')} className={cn("rounded-full border", activeFilter === 'INVOICES' ? "bg-cyan-500/10 text-cyan-400 border-cyan-500/20" : "border-transparent text-muted-foreground")}>Facturas</Button>
            {flags.openBanking && (
              <Button variant="ghost" size="sm" onClick={() => setActiveFilter('BANKS')} className={cn("rounded-full border", activeFilter === 'BANKS' ? "bg-emerald-500/10 text-emerald-400 border-emerald-500/20 flex items-center gap-1" : "border-transparent text-muted-foreground flex items-center gap-1")}>
                  <Wallet className="w-3.5 h-3.5" /> Bancos
              </Button>
            )}
            <Button variant="ghost" size="sm" onClick={() => setActiveFilter('Z_REPORTS')} className={cn("rounded-full border", activeFilter === 'Z_REPORTS' ? "bg-violet-500/10 text-violet-400 border-violet-500/20" : "border-transparent text-muted-foreground")}>Cierres Z</Button>
            <Button variant="ghost" size="sm" onClick={() => setActiveFilter('PENDING_PAYMENT')} className={cn("rounded-full border", activeFilter === 'PENDING_PAYMENT' ? "bg-amber-500/10 text-amber-400 border-amber-500/20" : "border-transparent text-muted-foreground")}>Pendientes de Pago</Button>
            <Button variant="ghost" size="sm" onClick={() => setActiveFilter('AI_ALERTS')} className={cn("rounded-full border", activeFilter === 'AI_ALERTS' ? "bg-red-500/10 text-red-400 border-red-500/20 flex items-center gap-1" : "border-transparent text-muted-foreground flex items-center gap-1")}>
                <AlertTriangle className="w-3.5 h-3.5" /> Alertas IA
            </Button>
        </div>
      </div>

      {/* Results List */}
      <div className="space-y-3">
        {loading ? (
            <LedgerHistorySkeleton count={6} />
        ) : filteredOperations.length === 0 ? (
            <div className="text-center py-16 bg-white/5 rounded-xl border border-dashed border-white/5">
                <Filter className="w-10 h-10 mx-auto text-muted-foreground opacity-30 mb-4" />
                {activeFilter === 'BANKS' ? (
                    <>
                       <h3 className="text-lg font-medium text-white/80">No hay movimientos bancarios</h3>
                       <p className="text-sm text-muted-foreground mt-1">Forzar sincronización desde Ajustes.</p>
                    </>
                ) : (
                    <>
                       <h3 className="text-lg font-medium text-white/80">No se encontraron operaciones</h3>
                       <p className="text-sm text-muted-foreground mt-1">Intenta con otra combinación de filtros.</p>
                    </>
                )}
            </div>
        ) : (
            filteredOperations.map((op) => {
                const isExpanded = expandedId === op.id
                const config = typeConfig[op.type]
                const TypeIcon = config.icon
                const payConf = paymentConfig[op.paymentStatus]

                return (
                    <Card 
                        key={op.id} 
                        className={cn(
                            "bg-[#0a0a0a] transition-all group overflow-hidden border",
                            isExpanded ? "border-violet-500/40 ring-1 ring-violet-500/20" : "border-white/5 hover:border-white/20",
                            op.paymentStatus === 'OVERDUE' && !isExpanded ? "border-red-500/40" : ""
                        )}
                    >
                        {/* Summary Row (Clickable) */}
                        <div 
                           className="p-4 flex items-center justify-between gap-4 cursor-pointer"
                           onClick={() => setExpandedId(isExpanded ? null : op.id)}
                        >
                            <div className="flex items-center gap-4 flex-1 min-w-0">
                                {/* Icon */}
                                <div className={cn("w-12 h-12 rounded-xl flex items-center justify-center border shrink-0", config.bg)}>
                                    <TypeIcon className={cn("w-6 h-6", config.color)} />
                                </div>
                                
                                <div className="min-w-0 flex-1">
                                    <div className="flex items-center gap-2 mb-0.5">
                                        <h3 className="font-bold text-white/90 truncate text-sm md:text-base">{op.title}</h3>
                                        {op.paymentStatus !== 'N/A' && (
                                            <span className={cn("px-1.5 py-0.5 flex items-center gap-1 rounded text-[10px] font-bold tracking-wider border", payConf.bg, payConf.color)}>
                                                {op.paymentStatus === 'OVERDUE' && <AlertTriangle className="w-2.5 h-2.5" />}
                                                {payConf.label}
                                            </span>
                                        )}
                                        {op.status === 'PENDING' && op.type === 'bank_transaction' && (
                                            <span className="px-1.5 py-0.5 rounded text-[10px] font-bold tracking-wider border bg-amber-500/10 text-amber-400 border-amber-500/20">
                                                Pendiente
                                            </span>
                                        )}
                                    </div>
                                    <div className="flex items-center gap-3 text-xs text-muted-foreground">
                                        <div className="truncate hidden sm:block max-w-[200px] md:max-w-xs">{op.description || 'Sin descripción'}</div>
                                        <span className="w-1 h-1 rounded-full bg-white/20 shrink-0 hidden sm:block" />
                                        <time>
                                          {Number.isNaN(Date.parse(op.date))
                                            ? '-'
                                            : new Date(op.date).toLocaleString('es-ES', { day: '2-digit', month: 'short' })}
                                        </time>
                                    </div>
                                </div>
                            </div>

                            <div className="flex items-center gap-4 shrink-0">
                                <div className="text-right">
                                    <div className="text-sm md:text-base font-mono font-bold">{formatCurrency(op.amount)}</div>
                                    {op.status === 'ERROR' && <span className="text-[10px] text-red-400 font-bold uppercase">Fallido</span>}
                                </div>
                                <ChevronDown className={cn("w-5 h-5 text-muted-foreground transition-transform", isExpanded && "rotate-180")} />
                            </div>
                        </div>

                        {/* Expanded Area (Trust Indicators & Details) */}
                        {isExpanded && (
                            <div className="px-4 pb-4 pt-2 border-t border-white/5 bg-black/20 animate-in fade-in slide-in-from-top-2 duration-300">
                                {op.aiWarnings && op.aiWarnings.length > 0 && (
                                    <div className="mb-4 bg-amber-500/10 border border-amber-500/20 rounded-lg p-3">
                                        <div className="flex items-center gap-2 text-amber-500 mb-1">
                                            <AlertTriangle className="w-4 h-4" />
                                            <h4 className="font-bold text-xs uppercase tracking-wide">Shield Anti-Hermes</h4>
                                        </div>
                                        {op.aiWarnings.map((warning, idx) => (
                                            <p key={idx} className="text-sm text-amber-200/80 mt-1">{warning}</p>
                                        ))}
                                    </div>
                                )}

                                {op.extractedItems && op.extractedItems.length > 0 && (
                                    <div className="space-y-2">
                                        <h4 className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground flex items-center gap-1">
                                           <Check className="w-3 h-3 text-emerald-500" /> Líneas Extraídas (IA)
                                        </h4>
                                        <div className="bg-[#0f0f0f] border border-white/5 rounded-lg p-3 space-y-2">
                                            {op.extractedItems.map((item, idx) => (
                                                <div key={idx} className="flex justify-between items-center text-sm">
                                                    <span className="text-white/80">{item.name} <span className="text-muted-foreground ml-1">x{item.quantity}</span></span>
                                                    <span className="font-mono text-white/60">{item.price.toFixed(2)} €</span>
                                                </div>
                                            ))}
                                            <div className="pt-2 mt-2 border-t border-white/5 flex justify-between items-center">
                                                <span className="text-xs text-muted-foreground">Total Calculado</span>
                                                <span className="font-mono text-sm font-bold text-white">{op.extractedItems.length > 0 ? op.extractedItems.reduce((acc, curr) => acc + (curr.price * curr.quantity), 0).toFixed(2) : '0.00'} €</span>
                                            </div>
                                        </div>
                                    </div>
                                )}

                                {op.dueDate && (
                                    <div className="mt-4 flex items-center gap-2 text-sm text-muted-foreground bg-white/5 p-3 rounded-lg border border-white/5">
                                        <Calendar className="w-4 h-4" />
                                        <span>Vencimiento programado: <strong className={op.paymentStatus === 'OVERDUE' ? 'text-red-400 font-bold ml-1' : 'text-white font-bold ml-1'}>{new Date(op.dueDate).toLocaleDateString('es-ES')}</strong></span>
                                    </div>
                                )}

                                {!op.aiWarnings && !op.extractedItems && !op.dueDate && (
                                    <div className="text-center py-4 text-sm text-muted-foreground">
                                        No hay información adicional (metadata) para esta operación.
                                    </div>
                                )}
                            </div>
                        )}
                    </Card>
                )
            })
        )}
      </div>
    </div>
  )
}
