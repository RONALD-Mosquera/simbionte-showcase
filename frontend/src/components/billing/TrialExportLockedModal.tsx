"use client"

import React, { useEffect, useState } from "react"
import { useRouter } from "next/navigation"
import { Lock, Loader2, Sparkles, CheckCircle2 } from "lucide-react"
import { toast } from "sonner"
import { Dialog } from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { useAuthStore } from "@/stores/authStore"
import { api, BillingApiError, type CheckoutCycle } from "@/services/apiGateway"
import { TRIAL_EXPORT_LOCKED_EVENT, type TrialExportLockedDetail } from "@/services/api"

const SALES_REP_STORAGE_KEY = "simbionte_sales_rep_code"
const SALES_REP_CODE_RE = /^[A-Za-z0-9_-]{1,64}$/

interface TrialExportLockedModalProps {
  isOpen?: boolean
  onClose?: () => void
  detail?: string
}

function readStoredSalesRepCode(): string | undefined {
  if (typeof window === "undefined") return undefined
  try {
    const stored = window.sessionStorage.getItem(SALES_REP_STORAGE_KEY)?.trim() || ""
    return SALES_REP_CODE_RE.test(stored) ? stored : undefined
  } catch {
    return undefined
  }
}

export function TrialExportLockedModal({
  isOpen: controlledOpen,
  onClose: controlledOnClose,
  detail: controlledDetail,
}: TrialExportLockedModalProps) {
  const router = useRouter()
  const { user, isAuthenticated } = useAuthStore()
  const [eventOpen, setEventOpen] = useState(false)
  const [eventDetail, setEventDetail] = useState<string | undefined>(undefined)
  const [immediateCycle, setImmediateCycle] = useState<"monthly" | "semiannual">("monthly")
  const [loadingCycle, setLoadingCycle] = useState<CheckoutCycle | null>(null)

  useEffect(() => {
    const handleLocked = (ev: Event) => {
      const customEv = ev as CustomEvent<TrialExportLockedDetail | undefined>
      setEventDetail(customEv.detail?.detail)
      setEventOpen(true)
    }
    window.addEventListener(TRIAL_EXPORT_LOCKED_EVENT, handleLocked)
    return () => {
      window.removeEventListener(TRIAL_EXPORT_LOCKED_EVENT, handleLocked)
    }
  }, [])

  const isOpen = controlledOpen ?? eventOpen
  const detailText =
    controlledDetail ||
    eventDetail ||
    "Las exportaciones CSV/JSON y descargas fiscales permanecen bloqueadas durante los 7 días de Despliegue y Auditoría Inicial."

  const handleClose = () => {
    if (controlledOnClose) {
      controlledOnClose()
    } else {
      setEventOpen(false)
    }
  }

  const startImmediateCheckout = async (cycle: CheckoutCycle) => {
    if (loadingCycle) return

    if (!isAuthenticated || !user) {
      handleClose()
      router.push(`/login?redirect=${encodeURIComponent(`/pricing?cycle=${cycle}&upgrade=1`)}`)
      return
    }

    const salesRepCode = readStoredSalesRepCode()
    setLoadingCycle(cycle)
    try {
      const session = await api.createCheckoutSession({
        cycle,
        skip_trial: true,
        ...(salesRepCode ? { sales_rep_code: salesRepCode } : {}),
      })
      const win =
        typeof window !== "undefined"
          ? (window as unknown as {
              LemonSqueezy?: { Setup: () => void; Url: { Open: (url: string) => void } }
            })
          : undefined
      if (win?.LemonSqueezy?.Url?.Open) {
        win.LemonSqueezy.Url.Open(session.checkout_url)
      } else {
        window.open(session.checkout_url, "_blank", "noopener,noreferrer")
      }
      handleClose()
    } catch (error: unknown) {
      if (error instanceof BillingApiError) {
        if (error.status === 401 || error.code === "unauthorized") {
          handleClose()
          router.push("/login?redirect=/pricing")
          return
        }
        if (error.code === "onboarding_incomplete") {
          toast.warning("Completa tus datos fiscales y WhatsApp", {
            description: error.message,
          })
          handleClose()
          router.push("/register/onboarding")
          return
        }
        toast.error("No se pudo iniciar la activación inmediata", {
          description: error.message,
        })
        return
      }
      toast.error("No se pudo iniciar la activación inmediata", {
        description:
          error instanceof Error ? error.message : "Inténtalo de nuevo en unos segundos.",
      })
    } finally {
      setLoadingCycle(null)
    }
  }

  return (
    <Dialog
      isOpen={isOpen}
      onClose={handleClose}
      title="Desbloquea tus Exportaciones y Plan Completo"
    >
      <div className="space-y-5 text-sm text-zinc-300">
        <div className="rounded-xl border border-[#EF4444]/30 bg-[#EF4444]/10 p-4 flex items-start gap-3">
          <Lock className="w-5 h-5 text-[#EF4444] shrink-0 mt-0.5" />
          <div className="space-y-1">
            <p className="font-semibold text-white">
              Exportación restringida en Despliegue y Auditoría Inicial
            </p>
            <p className="text-xs text-zinc-300 leading-relaxed">{detailText}</p>
          </div>
        </div>

        <div className="rounded-xl border border-white/10 bg-zinc-950/80 p-4 space-y-2.5 text-xs">
          <p className="font-bold text-white uppercase tracking-wider text-[11px]">
            Al activar tu licencia completa hoy desbloqueas al instante:
          </p>
          <ul className="space-y-1.5 text-zinc-300">
            <li className="flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-[#00FF66] shrink-0" />
              <span>Exportación ilimitada CSV/JSON de facturas conciliadas, cuadrantes e informes</span>
            </li>
            <li className="flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-[#00FF66] shrink-0" />
              <span>Hasta 500 documentos OCR/mes e histórico bancario PSD2 de 180 días</span>
            </li>
          </ul>
        </div>

        <div className="space-y-2">
          <p className="text-[11px] font-bold uppercase tracking-wider text-zinc-400">
            Ciclo de activación directa (sin espera hasta el día 7):
          </p>
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={() => setImmediateCycle("monthly")}
              className={`rounded-xl border px-3 py-2 text-left transition-all text-xs ${
                immediateCycle === "monthly"
                  ? "border-[#7C3AED] bg-[#7C3AED]/15 text-white"
                  : "border-white/10 bg-zinc-900/60 text-zinc-400 hover:border-white/20"
              }`}
            >
              <span className="block font-bold">Mensual</span>
              <span className="text-[11px] text-zinc-400">149 € / mes + IVA</span>
            </button>
            <button
              type="button"
              onClick={() => setImmediateCycle("semiannual")}
              className={`rounded-xl border px-3 py-2 text-left transition-all text-xs ${
                immediateCycle === "semiannual"
                  ? "border-[#7C3AED] bg-[#7C3AED]/15 text-white"
                  : "border-white/10 bg-zinc-900/60 text-zinc-400 hover:border-white/20"
              }`}
            >
              <span className="block font-bold">Semestral</span>
              <span className="text-[11px] text-zinc-400">129 € / mes + IVA (774 €)</span>
            </button>
          </div>
        </div>

        <div className="flex flex-col gap-2.5 pt-1">
          <Button
            type="button"
            disabled={loadingCycle !== null}
            onClick={() => void startImmediateCheckout(immediateCycle)}
            className="w-full h-11 bg-[#7C3AED] hover:bg-[#6D28D9] text-white font-bold rounded-xl gap-2"
          >
            {loadingCycle === immediateCycle ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Lock className="w-4 h-4" />
            )}
            Activar Plan Completo y Desbloquear Exportaciones Ahora
          </Button>

          <Button
            type="button"
            disabled={loadingCycle !== null}
            onClick={() => void startImmediateCheckout("annual")}
            className="w-full h-11 bg-[#00FF66] hover:bg-[#00cc52] text-black font-black rounded-xl gap-2"
          >
            {loadingCycle === "annual" ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Sparkles className="w-4 h-4" />
            )}
            Cambiar a Plan Anual (1.428 € + IVA — Ahorro 20%)
          </Button>
        </div>
      </div>
    </Dialog>
  )
}
