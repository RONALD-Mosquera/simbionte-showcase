"use client"

import React, { useEffect, useState } from "react"
import Link from "next/link"
import { ArrowUpRight, ShieldCheck, Sparkles } from "lucide-react"
import { useAuthStore } from "@/stores/authStore"
import { api, type BillingUsage } from "@/services/apiGateway"
import { computeBetaRemainingDays, isBetaFounderUser, resolveFeatureFlags } from "@/lib/featureFlags"

const DAY_MS = 1000 * 60 * 60 * 24

export function computeTrialDayNumber(trialEndsAt?: string | null): number {
  if (!trialEndsAt) return 1
  const endMs = Date.parse(trialEndsAt)
  if (Number.isNaN(endMs)) return 1
  const remainingDays = Math.ceil((endMs - Date.now()) / DAY_MS)
  return Math.min(7, Math.max(1, 8 - remainingDays))
}

export function TrialCalibrationBanner() {
  const { user, accessToken } = useAuthStore()
  const [billingUsage, setBillingUsage] = useState<BillingUsage | null>(null)

  useEffect(() => {
    if (!accessToken) return
    let ignore = false

    const loadUsage = async () => {
      try {
        const usage = await api.getBillingUsage()
        if (!ignore) {
          setBillingUsage(usage)
        }
      } catch {
        // Resiliente ante modo offline o errores transitorios
      }
    }

    void loadUsage()

    const handleRefresh = () => {
      void loadUsage()
    }
    window.addEventListener("balanceUpdated", handleRefresh)
    window.addEventListener("profileUpdated", handleRefresh)
    window.addEventListener("invoiceUploaded", handleRefresh)
    return () => {
      ignore = true
      window.removeEventListener("balanceUpdated", handleRefresh)
      window.removeEventListener("profileUpdated", handleRefresh)
      window.removeEventListener("invoiceUploaded", handleRefresh)
    }
  }, [accessToken])

  const flags = resolveFeatureFlags(user)
  const isBetaFounder =
    isBetaFounderUser(user) || billingUsage?.plan === "BETA_FOUNDER"
  const isOnTrial =
    !isBetaFounder &&
    (user?.subscription_status === "ON_TRIAL" || billingUsage?.plan === "PRO_TRIAL")

  if (!isOnTrial && !isBetaFounder) return null

  const usedDocs = billingUsage?.used ?? user?.restaurant?.current_invoice_count ?? 0

  if (isBetaFounder) {
    const betaDaysLeft = computeBetaRemainingDays(user?.beta_expires_at)
    const betaLimit = billingUsage?.limit ?? user?.beta_monthly_invoice_limit ?? 150

    return (
      <div className="w-full border-b border-[#00FF66]/25 bg-[#09090B]/95 backdrop-blur-md px-3 sm:px-6 py-2">
        <div className="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex items-center gap-2 text-zinc-200 min-w-0">
            <span className="inline-flex items-center justify-center p-1 rounded-md bg-[#00FF66]/15 border border-[#00FF66]/35 text-[#00FF66] shrink-0">
              <Sparkles className="w-3.5 h-3.5" />
            </span>
            <span className="font-semibold tracking-tight truncate">
              Programa Beta Fundadores
              {betaDaysLeft !== null ? ` · ${betaDaysLeft} días restantes` : ""}
              {` (${usedDocs} / ${betaLimit} docs OCR este mes)`}
            </span>
          </div>
          <span className="inline-flex items-center rounded-lg bg-[#00FF66]/10 border border-[#00FF66]/30 px-2.5 py-0.5 text-[11px] font-bold text-[#00FF66] shrink-0">
            Acceso Completo Activo
          </span>
        </div>
      </div>
    )
  }

  const dayNumber = computeTrialDayNumber(user?.trial_ends_at)
  const maxDocs = billingUsage?.limit ?? 30

  return (
    <div className="w-full border-b border-[#7C3AED]/30 bg-[#09090B]/95 backdrop-blur-md px-3 sm:px-6 py-2">
      <div className="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2 text-zinc-200 min-w-0">
          <span className="inline-flex items-center justify-center p-1 rounded-md bg-[#7C3AED]/20 border border-[#7C3AED]/40 text-[#7C3AED] shrink-0">
            <ShieldCheck className="w-3.5 h-3.5" />
          </span>
          <span className="font-semibold tracking-tight truncate">
            Despliegue y Auditoría Inicial — Día {dayNumber} de 7 ({usedDocs} / {maxDocs} docs de calibración)
          </span>
        </div>

        {flags.billingCheckout && (
          <Link
            href="/pricing?cycle=annual&upgrade=1"
            className="inline-flex items-center gap-1 rounded-lg bg-[#00FF66]/15 hover:bg-[#00FF66]/25 border border-[#00FF66]/35 px-2.5 py-1 text-[11px] font-bold text-[#00FF66] transition-colors shrink-0"
          >
            Activar Plan Completo
            <ArrowUpRight className="w-3 h-3" />
          </Link>
        )}
      </div>
    </div>
  )
}
