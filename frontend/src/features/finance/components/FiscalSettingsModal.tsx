"use client"

import { useState, useEffect } from "react"
import { motion, AnimatePresence } from "framer-motion"
import { X, Percent, Landmark, ShieldAlert, Loader2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Card } from "@/components/ui/card"
import { api } from "@/services/apiGateway"
import type { FiscalConfig } from "@/services/api"
import { toast } from "sonner"

export interface FiscalSettingsValues {
  irpf_rate: number
  iva_rate: number
  monthly_social_security: number
}

interface FiscalSettingsModalProps {
  isOpen: boolean
  onClose: () => void
  config: FiscalSettingsValues
  onSaved: (config: FiscalConfig) => void | Promise<void>
}

interface FormState {
  irpf_rate: string
  iva_rate: string
  monthly_social_security: string
}

function toFormState(config: FiscalSettingsValues): FormState {
  return {
    irpf_rate: String(config.irpf_rate ?? 15),
    iva_rate: String(config.iva_rate ?? 21),
    monthly_social_security: String(config.monthly_social_security ?? 0),
  }
}

export function FiscalSettingsModal({ isOpen, onClose, config, onSaved }: FiscalSettingsModalProps) {
  const [formData, setFormData] = useState<FormState>(() => toFormState(config))
  const [isSaving, setIsSaving] = useState(false)

  useEffect(() => {
    if (isOpen) {
      setFormData(toFormState(config))
    }
  }, [config, isOpen])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()

    const irpfRate = formData.irpf_rate === "" ? 0 : Number(formData.irpf_rate)
    const ivaRate = formData.iva_rate === "" ? 0 : Number(formData.iva_rate)
    const monthlySS = formData.monthly_social_security === "" ? 0 : Number(formData.monthly_social_security)

    if (!Number.isFinite(irpfRate) || irpfRate < 0 || irpfRate > 60) {
      toast.error("Valor de IRPF inválido", { description: "Debe estar entre 0% y 60%." })
      return
    }
    if (!Number.isFinite(ivaRate) || ivaRate < 0 || ivaRate > 30) {
      toast.error("Valor de IVA inválido", { description: "Debe estar entre 0% y 30%." })
      return
    }
    if (!Number.isFinite(monthlySS) || monthlySS < 0) {
      toast.error("Valor de Seguridad Social inválido", { description: "No puede ser negativo." })
      return
    }

    setIsSaving(true)
    try {
      const saved = await api.updateFiscalConfig({
        irpf_rate: irpfRate,
        iva_rate: ivaRate,
        monthly_social_security: monthlySS,
      })
      toast.success("Configuración fiscal guardada", {
        description: "La proyección tributaria se ha actualizado con tus parámetros reales.",
      })
      await onSaved(saved)
      onClose()
    } catch (err) {
      const message = err instanceof Error ? err.message : "Error inesperado al guardar."
      toast.error("No se pudo guardar la configuración", {
        description: message,
      })
    } finally {
      setIsSaving(false)
    }
  }

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const { name, value } = e.target
    if (value === "" || /^\d*\.?\d{0,2}$/.test(value)) {
      setFormData((prev) => ({ ...prev, [name]: value }))
    }
  }

  return (
    <AnimatePresence>
      {isOpen && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm overflow-y-auto">
          <motion.div
            initial={{ opacity: 0, scale: 0.95, y: 20 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.95, y: 20 }}
            className="w-full max-w-md max-h-[90vh] overflow-y-auto my-auto"
          >
            <Card className="relative overflow-hidden border-white/10 bg-zinc-900 shadow-2xl">
              <div className="p-5 sm:p-6 border-b border-white/5 flex items-center justify-between bg-gradient-to-r from-amber-500/10 to-transparent">
                <div className="flex items-center gap-3 min-w-0">
                  <div className="p-2 bg-amber-500/20 rounded-lg border border-amber-500/30 shrink-0">
                    <ShieldAlert className="w-5 h-5 text-amber-500" />
                  </div>
                  <div className="min-w-0">
                    <h2 className="text-lg sm:text-xl font-bold text-white truncate">Configuración Fiscal</h2>
                    <p className="text-xs text-zinc-400">Variables reales para tu proyección tributaria</p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={onClose}
                  disabled={isSaving}
                  aria-label="Cerrar configuración fiscal"
                  className="p-2 hover:bg-white/5 rounded-full transition-colors text-zinc-400 hover:text-white shrink-0"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              <div className="p-5 sm:p-6">
                <form onSubmit={handleSubmit} className="space-y-5">
                  <div className="grid grid-cols-1 gap-4">
                    <div className="space-y-2">
                      <label htmlFor="fiscal-irpf-input" className="text-sm font-medium text-zinc-300 flex items-center gap-2">
                        <Percent className="w-4 h-4 text-purple-400 shrink-0" />
                        IRPF Estimado / Retenido (%)
                      </label>
                      <Input
                        id="fiscal-irpf-input"
                        name="irpf_rate"
                        inputMode="decimal"
                        value={formData.irpf_rate}
                        onChange={handleChange}
                        placeholder="15"
                        disabled={isSaving}
                        className="bg-white/5 border-white/10 text-white h-12 text-lg focus:ring-amber-500"
                      />
                    </div>

                    <div className="space-y-2">
                      <label htmlFor="fiscal-iva-input" className="text-sm font-medium text-zinc-300 flex items-center gap-2">
                        <Percent className="w-4 h-4 text-cyan-400 shrink-0" />
                        IVA Promedio (%)
                      </label>
                      <Input
                        id="fiscal-iva-input"
                        name="iva_rate"
                        inputMode="decimal"
                        value={formData.iva_rate}
                        onChange={handleChange}
                        placeholder="21"
                        disabled={isSaving}
                        className="bg-white/5 border-white/10 text-white h-12 text-lg focus:ring-amber-500"
                      />
                    </div>

                    <div className="space-y-2">
                      <label htmlFor="fiscal-ss-input" className="text-sm font-medium text-zinc-300 flex items-center gap-2">
                        <Landmark className="w-4 h-4 text-sky-400 shrink-0" />
                        Seguridad Social Mensual (€)
                      </label>
                      <Input
                        id="fiscal-ss-input"
                        name="monthly_social_security"
                        inputMode="decimal"
                        value={formData.monthly_social_security}
                        onChange={handleChange}
                        placeholder="0.00"
                        disabled={isSaving}
                        className="bg-white/5 border-white/10 text-white h-12 text-lg focus:ring-amber-500"
                      />
                    </div>
                  </div>

                  <Button
                    type="submit"
                    disabled={isSaving}
                    className="w-full bg-amber-600 hover:bg-amber-700 text-black h-12 text-md font-bold shadow-lg shadow-amber-900/20 gap-2"
                  >
                    {isSaving ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin" />
                        Guardando...
                      </>
                    ) : (
                      "Guardar Configuración"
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
