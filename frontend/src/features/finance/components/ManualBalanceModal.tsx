"use client"

import { useState } from "react"
import { motion, AnimatePresence } from "framer-motion"
import { X, Landmark, Bitcoin, PlusCircle, Banknote, Loader2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Card } from "@/components/ui/card"
import { api } from "@/services/apiGateway"
import { toast } from "sonner"

interface ManualBalanceModalProps {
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

export function ManualBalanceModal({ isOpen, onClose }: ManualBalanceModalProps) {
  const [cashBalance, setCashBalance] = useState("")
  const [bankBalance, setBankBalance] = useState("")
  const [cryptoBalance, setCryptoBalance] = useState("")
  const [isSubmitting, setIsSubmitting] = useState(false)

  const cashNum = parseNonNegativeMoney(cashBalance) ?? 0
  const bankNum = parseNonNegativeMoney(bankBalance) ?? 0
  const cryptoNum = parseNonNegativeMoney(cryptoBalance) ?? 0
  const previewTotal = cashNum + bankNum + cryptoNum

  const resetForm = () => {
    setCashBalance("")
    setBankBalance("")
    setCryptoBalance("")
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (isSubmitting) return

    const cashVal = parseNonNegativeMoney(cashBalance)
    const bankVal = parseNonNegativeMoney(bankBalance)
    const cryptoVal = parseNonNegativeMoney(cryptoBalance)

    if (cashVal === null || bankVal === null || cryptoVal === null) {
      toast.error("Introduce saldos numéricos válidos mayores o iguales a 0.")
      return
    }

    setIsSubmitting(true)
    try {
      const created = await api.createManualBalance({
        cash_balance: cashVal,
        bank_balance: bankVal,
        crypto_balance: cryptoVal,
      })

      toast.success("Saldo manual actualizado", {
        description: `Tesorería registrada: ${Number(created.total_balance ?? previewTotal).toFixed(2)} €`,
      })
      if (typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("balanceUpdated"))
      }
      resetForm()
      onClose()
    } catch (err: unknown) {
      const msg = err instanceof Error && err.message ? err.message : "No se pudo guardar el saldo manual."
      toast.error("Error al actualizar saldo", { description: msg })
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
            <Card className="relative overflow-hidden border-white/5 bg-zinc-900 shadow-2xl">
              <div className="p-6 border-b border-white/5 flex items-center justify-between bg-gradient-to-r from-emerald-500/10 to-transparent">
                <div className="flex items-center gap-3">
                  <div className="p-2 bg-emerald-500/20 rounded-lg">
                    <PlusCircle className="w-5 h-5 text-emerald-400" />
                  </div>
                  <div>
                    <h2 className="text-xl font-bold text-white">Ingresar Saldo</h2>
                    <p className="text-xs text-zinc-400">Actualiza tu tesorería manualmente</p>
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
                  <div className="rounded-lg border border-emerald-500/25 bg-emerald-500/10 p-3 text-[11px] text-zinc-300 leading-relaxed">
                    Registro manual declarado (deslinde Anti-HERMES: no sustituye a un extracto bancario PSD2).
                  </div>

                  <div className="grid grid-cols-1 gap-4">
                    <div className="space-y-1.5">
                      <label className="text-sm font-medium text-zinc-300 flex items-center gap-2">
                        <Banknote className="w-4 h-4 text-emerald-400" />
                        Saldo en Efectivo (€)
                      </label>
                      <Input
                        name="efectivo"
                        type="number"
                        step="0.01"
                        min="0"
                        inputMode="decimal"
                        value={cashBalance}
                        onChange={(e) => setCashBalance(e.target.value)}
                        disabled={isSubmitting}
                        placeholder="0.00"
                        className="bg-white/5 border-white/10 text-white h-11 text-lg focus:ring-emerald-500"
                      />
                    </div>

                    <div className="space-y-1.5">
                      <label className="text-sm font-medium text-zinc-300 flex items-center gap-2">
                        <Landmark className="w-4 h-4 text-blue-400" />
                        Saldo en Banco (€)
                      </label>
                      <Input
                        name="banco"
                        type="number"
                        step="0.01"
                        min="0"
                        inputMode="decimal"
                        value={bankBalance}
                        onChange={(e) => setBankBalance(e.target.value)}
                        disabled={isSubmitting}
                        placeholder="0.00"
                        className="bg-white/5 border-white/10 text-white h-11 text-lg focus:ring-emerald-500"
                      />
                    </div>

                    <div className="space-y-1.5">
                      <label className="text-sm font-medium text-zinc-300 flex items-center gap-2">
                        <Bitcoin className="w-4 h-4 text-amber-400" />
                        Otros / Reservas (€)
                      </label>
                      <Input
                        name="criptomonedas"
                        type="number"
                        step="0.01"
                        min="0"
                        inputMode="decimal"
                        value={cryptoBalance}
                        onChange={(e) => setCryptoBalance(e.target.value)}
                        disabled={isSubmitting}
                        placeholder="0.00"
                        className="bg-white/5 border-white/10 text-white h-11 text-lg focus:ring-emerald-500"
                      />
                    </div>
                  </div>

                  <div className="rounded-xl bg-black/40 border border-white/10 px-4 py-3 flex items-center justify-between">
                    <span className="text-xs text-zinc-400">Saldo Total Declarado</span>
                    <span className="text-lg font-bold font-mono text-[#00FF66]">
                      {previewTotal.toFixed(2)} €
                    </span>
                  </div>

                  <Button
                    type="submit"
                    disabled={isSubmitting}
                    className="w-full bg-emerald-600 hover:bg-emerald-700 text-white h-11 text-sm font-bold shadow-lg shadow-emerald-900/20 gap-2 disabled:opacity-50"
                  >
                    {isSubmitting ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin" />
                        Guardando Saldo...
                      </>
                    ) : (
                      "Guardar Saldo"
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
