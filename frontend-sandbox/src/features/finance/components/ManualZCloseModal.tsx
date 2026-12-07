"use client"

import { useState } from "react"
import { motion, AnimatePresence } from "framer-motion"
import { X, Calculator, CreditCard, Send, Banknote, ListFilter, CheckCircle2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Card } from "@/components/ui/card"

interface ManualZCloseModalProps {
  isOpen: boolean
  onClose: () => void
}

export function ManualZCloseModal({ isOpen, onClose }: ManualZCloseModalProps) {
  const [formData, setFormData] = useState({
    efectivo: "",
    tarjeta: "",
    transferencia: "",
    gastos: ""
  })
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [showSuccess, setShowSuccess] = useState(false)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setIsSubmitting(true)
    
    // Simular envío a API mock

    await new Promise(resolve => setTimeout(resolve, 1500))
    
    setIsSubmitting(false)
    setShowSuccess(true)
    
    setTimeout(() => {
      setShowSuccess(false)
      onClose()
      setFormData({ efectivo: "", tarjeta: "", transferencia: "", gastos: "" })
    }, 2000)
  }

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const { name, value } = e.target
    if (value === "" || /^\d*\.?\d*$/.test(value)) {
      setFormData(prev => ({ ...prev, [name]: value }))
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
            <Card className="relative overflow-hidden border-white/5 bg-zinc-900 shadow-[0_0_40px_rgba(204,255,0,0.05)]">
              {/* Header */}
              <div className="p-6 border-b border-white/5 flex items-center justify-between bg-gradient-to-r from-violet-500/10 to-transparent">
                <div className="flex items-center gap-3">
                  <div className="p-2 bg-violet-500/20 rounded-lg">
                    <Calculator className="w-5 h-5 text-violet-400" />
                  </div>
                  <div>
                    <h2 className="text-xl font-bold text-white">Cierre Z Manual</h2>
                    <p className="text-xs text-zinc-400">Introduce las ventas del día</p>
                  </div>
                </div>
                <button 
                  onClick={onClose}
                  className="p-2 hover:bg-white/5 rounded-full transition-colors text-zinc-400 hover:text-white"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              {/* Form Content */}
              <div className="p-6">
                {!showSuccess ? (
                  <form onSubmit={handleSubmit} className="space-y-5">
                    <div className="grid grid-cols-1 gap-4">
                      {/* Efectivo */}
                      <div className="space-y-2">
                        <label className="text-sm font-medium text-zinc-300 flex items-center gap-2">
                          <Banknote className="w-4 h-4 text-emerald-400" />
                          Efectivo (€)
                        </label>
                        <Input
                          name="efectivo"
                          value={formData.efectivo}
                          onChange={handleChange}
                          placeholder="0.00"
                          className="bg-white/5 border-white/10 text-white h-12 text-lg focus:ring-violet-500"
                        />
                      </div>

                      {/* Tarjeta */}
                      <div className="space-y-2">
                        <label className="text-sm font-medium text-zinc-300 flex items-center gap-2">
                          <CreditCard className="w-4 h-4 text-blue-400" />
                          Tarjeta (€)
                        </label>
                        <Input
                          name="tarjeta"
                          value={formData.tarjeta}
                          onChange={handleChange}
                          placeholder="0.00"
                          className="bg-white/5 border-white/10 text-white h-12 text-lg focus:ring-violet-500"
                        />
                      </div>

                      {/* Transferencia */}
                      <div className="space-y-2">
                        <label className="text-sm font-medium text-zinc-300 flex items-center gap-2">
                          <Send className="w-4 h-4 text-purple-400" />
                          Transferencia (€)
                        </label>
                        <Input
                          name="transferencia"
                          value={formData.transferencia}
                          onChange={handleChange}
                          placeholder="0.00"
                          className="bg-white/5 border-white/10 text-white h-12 text-lg focus:ring-violet-500"
                        />
                      </div>

                      {/* Gastos */}
                      <div className="space-y-2">
                        <label className="text-sm font-medium text-zinc-300 flex items-center gap-2">
                          <ListFilter className="w-4 h-4 text-rose-400" />
                          Gastos (€)
                        </label>
                        <Input
                          name="gastos"
                          value={formData.gastos}
                          onChange={handleChange}
                          placeholder="0.00"
                          className="bg-white/5 border-white/10 text-white h-12 text-lg focus:ring-violet-500"
                        />
                      </div>
                    </div>

                    <Button 
                      type="submit" 
                      disabled={isSubmitting}
                      className="w-full bg-violet-600 hover:bg-violet-700 text-white h-12 text-md font-bold shadow-lg shadow-violet-900/20 gap-2"
                    >
                      {isSubmitting ? (
                        <>Subiendo Cierre...</>
                      ) : (
                        <>Guardar Cierre Z</>
                      )}
                    </Button>
                  </form>
                ) : (
                  <motion.div 
                    initial={{ opacity: 0, scale: 0.9 }}
                    animate={{ opacity: 1, scale: 1 }}
                    className="flex flex-col items-center justify-center py-10 space-y-4"
                  >
                    <div className="w-16 h-16 bg-emerald-500/20 rounded-full flex items-center justify-center">
                      <CheckCircle2 className="w-10 h-10 text-emerald-500" />
                    </div>
                    <div className="text-center">
                      <h3 className="text-xl font-bold text-white">¡Cierre Guardado!</h3>
                      <p className="text-zinc-400 text-sm">Los datos se han sincronizado con éxito.</p>
                    </div>
                  </motion.div>
                )}
              </div>
            </Card>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  )
}
