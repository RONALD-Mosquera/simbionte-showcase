"use client"

import { useState } from "react"
import { motion, AnimatePresence } from "framer-motion"
import { X, Calculator, CreditCard, Send, Banknote, ListFilter, Calendar, Loader2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Card } from "@/components/ui/card"
import { api } from "@/services/apiGateway"
import { toast } from "sonner"

interface ManualZCloseModalProps {
  isOpen: boolean
  onClose: () => void
}

function parseNonNegativeMoney(raw: string): number | null {
  const normalized = raw.trim().replace(",", ".")
  if (!normalized) return 0
  const parsed = Number(normalized)
  if (!Number.isFinite(parsed) || parsed < 0) return null
  return Math.round(parsed * 100) / 100
}

export function ManualZCloseModal({ isOpen, onClose }: ManualZCloseModalProps) {
  const [closeDate, setCloseDate] = useState(() => new Date().toISOString().slice(0, 10))
  const [cash, setCash] = useState("")
  const [card, setCard] = useState("")
  const [transfer, setTransfer] = useState("")
  const [expenses, setExpenses] = useState("")
  const [isSubmitting, setIsSubmitting] = useState(false)

  const cashNum = parseNonNegativeMoney(cash) ?? 0
  const cardNum = parseNonNegativeMoney(card) ?? 0
  const transferNum = parseNonNegativeMoney(transfer) ?? 0
  const previewTotal = cashNum + cardNum + transferNum

  const resetForm = () => {
    setCloseDate(new Date().toISOString().slice(0, 10))
    setCash("")
    setCard("")
    setTransfer("")
    setExpenses("")
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (isSubmitting) return

    const cashVal = parseNonNegativeMoney(cash)
    const cardVal = parseNonNegativeMoney(card)
    const transferVal = parseNonNegativeMoney(transfer)
    const expensesVal = parseNonNegativeMoney(expenses)

    if (cashVal === null || cardVal === null || transferVal === null || expensesVal === null) {
      toast.error("Introduce importes numéricos válidos mayores o iguales a 0.")
      return
    }

    if (cashVal + cardVal + transferVal <= 0 && expensesVal <= 0) {
      toast.error("Introduce al menos un importe mayor que 0,00 € para guardar el Cierre Z.")
      return
    }

    setIsSubmitting(true)
    try {
      const created = await api.createManualZClose({
        close_date: closeDate,
        cash_amount: cashVal,
        card_amount: cardVal,
        transfer_amount: transferVal,
        other_expenses: expensesVal,
      })

      toast.success("Cierre Z manual guardado", {
        description: `Ventas declaradas: ${Number(created.total_sales ?? previewTotal).toFixed(2)} € (${created.close_date}).`,
      })
      if (typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("balanceUpdated"))
      }
      resetForm()
      onClose()
    } catch (err: unknown) {
      const msg = err instanceof Error && err.message ? err.message : "No se pudo guardar el Cierre Z manual."
      toast.error("Error al registrar Cierre Z", { description: msg })
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <AnimatePresence>
      {isOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60 backdrop-blur-sm">
          <motion.div
            initial={{ opacity: 0, scale: 0.95, y: 20 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.95, y: 20 }}
            className="w-full max-w-md"
          >
            <Card className="relative overflow-hidden border-white/5 bg-zinc-900 shadow-2xl max-h-[90vh] overflow-y-auto">
              <div className="p-6 border-b border-white/5 flex items-center justify-between bg-gradient-to-r from-violet-500/10 to-transparent">
                <div className="flex items-center gap-3">
                  <div className="p-2 bg-violet-500/20 rounded-lg">
                    <Calculator className="w-5 h-5 text-violet-400" />
                  </div>
                  <div>
                    <h2 className="text-xl font-bold text-white">Cierre Z Manual</h2>
                    <p className="text-xs text-zinc-400">Introduce las ventas reales del día</p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={onClose}
                  disabled={isSubmitting}
                  className="p-2 hover:bg-white/5 rounded-full transition-colors text-zinc-400 hover:text-white disabled:opacity-50"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              <div className="p-6">
                <form onSubmit={handleSubmit} className="space-y-4">
                  <div className="rounded-lg border border-violet-500/25 bg-violet-500/10 p-3 text-[11px] text-zinc-300 leading-relaxed">
                    Registro operativo manual para cálculo de márgenes diarios (deslinde Anti-HERMES: no sustituye al TPV/SIF Veri*Factu).
                  </div>

                  <div className="space-y-1.5">
                    <label className="text-xs font-medium text-zinc-300 flex items-center gap-2">
                      <Calendar className="w-3.5 h-3.5 text-violet-400" />
                      Fecha de cierre
                    </label>
                    <Input
                      type="date"
                      value={closeDate}
                      onChange={(e) => setCloseDate(e.target.value)}
                      disabled={isSubmitting}
                      required
                      className="bg-white/5 border-white/10 text-white h-10 text-sm focus:ring-violet-500"
                    />
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-zinc-300 flex items-center gap-2">
                        <Banknote className="w-3.5 h-3.5 text-emerald-400" />
                        Efectivo (€)
                      </label>
                      <Input
                        name="efectivo"
                        type="number"
                        step="0.01"
                        min="0"
                        inputMode="decimal"
                        value={cash}
                        onChange={(e) => setCash(e.target.value)}
                        disabled={isSubmitting}
                        placeholder="0.00"
                        className="bg-white/5 border-white/10 text-white h-11 text-base focus:ring-violet-500"
                      />
                    </div>

                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-zinc-300 flex items-center gap-2">
                        <CreditCard className="w-3.5 h-3.5 text-blue-400" />
                        Tarjeta (€)
                      </label>
                      <Input
                        name="tarjeta"
                        type="number"
                        step="0.01"
                        min="0"
                        inputMode="decimal"
                        value={card}
                        onChange={(e) => setCard(e.target.value)}
                        disabled={isSubmitting}
                        placeholder="0.00"
                        className="bg-white/5 border-white/10 text-white h-11 text-base focus:ring-violet-500"
                      />
                    </div>

                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-zinc-300 flex items-center gap-2">
                        <Send className="w-3.5 h-3.5 text-purple-400" />
                        Transferencia (€)
                      </label>
                      <Input
                        name="transferencia"
                        type="number"
                        step="0.01"
                        min="0"
                        inputMode="decimal"
                        value={transfer}
                        onChange={(e) => setTransfer(e.target.value)}
                        disabled={isSubmitting}
                        placeholder="0.00"
                        className="bg-white/5 border-white/10 text-white h-11 text-base focus:ring-violet-500"
                      />
                    </div>

                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-zinc-300 flex items-center gap-2">
                        <ListFilter className="w-3.5 h-3.5 text-rose-400" />
                        Gastos de caja (€)
                      </label>
                      <Input
                        name="gastos"
                        type="number"
                        step="0.01"
                        min="0"
                        inputMode="decimal"
                        value={expenses}
                        onChange={(e) => setExpenses(e.target.value)}
                        disabled={isSubmitting}
                        placeholder="0.00"
                        className="bg-white/5 border-white/10 text-white h-11 text-base focus:ring-violet-500"
                      />
                    </div>
                  </div>

                  <div className="rounded-xl bg-black/40 border border-white/10 px-4 py-3 flex items-center justify-between">
                    <span className="text-xs text-zinc-400">Total Ventas Z</span>
                    <span className="text-lg font-bold font-mono text-[#00FF66]">
                      {previewTotal.toFixed(2)} €
                    </span>
                  </div>

                  <Button
                    type="submit"
                    disabled={isSubmitting}
                    className="w-full bg-violet-600 hover:bg-violet-700 text-white h-11 text-sm font-bold shadow-lg shadow-violet-900/20 gap-2 disabled:opacity-50"
                  >
                    {isSubmitting ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin" />
                        Guardando Cierre Z...
                      </>
                    ) : (
                      "Guardar Cierre Z"
                    )}
                  </Button>
                </form>
              </div>
            </Card>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  )
}
