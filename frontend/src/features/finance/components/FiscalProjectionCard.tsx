"use client"

import { useState, useMemo } from "react"
import { useRouter } from "next/navigation"
import { Card } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { Settings, ShieldAlert, BadgeInfo, Upload, SlidersHorizontal, Sparkles } from "lucide-react"
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Legend } from "recharts"
import type { FiscalProjection } from "@/services/api"
import { FiscalSettingsModal, type FiscalSettingsValues } from "./FiscalSettingsModal"
import { useChatStore } from "@/store/chatStore"
import { useAuthStore } from "@/stores/authStore"
import { resolveFeatureFlags } from "@/lib/featureFlags"

interface FiscalProjectionCardProps {
  fiscalProjection?: FiscalProjection
  onConfigSaved?: () => void | Promise<void>
}

const DEFAULT_CONFIG: FiscalSettingsValues = {
  irpf_rate: 15,
  iva_rate: 21,
  monthly_social_security: 0,
}

function formatEur(value: number): string {
  return value.toLocaleString("es-ES", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
}

export function FiscalProjectionCard({ fiscalProjection, onConfigSaved }: FiscalProjectionCardProps) {
  const router = useRouter()
  const user = useAuthStore((state) => state.user)
  const flags = resolveFeatureFlags(user)
  const openWithPrompt = useChatStore((state) => state.openWithPrompt)
  const [period, setPeriod] = useState<"month" | "quarter">("month")
  const [isSettingsOpen, setIsSettingsOpen] = useState(false)

  const activeConfig: FiscalSettingsValues = fiscalProjection?.config
    ? {
        irpf_rate: fiscalProjection.config.irpf_rate,
        iva_rate: fiscalProjection.config.iva_rate,
        monthly_social_security: fiscalProjection.config.monthly_social_security,
      }
    : DEFAULT_CONFIG

  const periodData = fiscalProjection?.[period]
  const hasData = Boolean(periodData?.has_data)

  const { totalDeuda, ivaCobrado, ivaPagado, ivaNeto, ivaToCompensate, chartData } = useMemo(() => {
    if (!periodData || !periodData.has_data) {
      return {
        totalDeuda: 0,
        ivaCobrado: 0,
        ivaPagado: 0,
        ivaNeto: 0,
        ivaToCompensate: 0,
        chartData: [],
      }
    }

    const positiveIva = Math.max(0, periodData.iva_neto)
    const compensateIva = periodData.iva_neto < 0 ? Math.abs(periodData.iva_neto) : 0

    return {
      totalDeuda: periodData.total_deuda,
      ivaCobrado: periodData.iva_cobrado,
      ivaPagado: periodData.iva_pagado,
      ivaNeto: periodData.iva_neto,
      ivaToCompensate: compensateIva,
      chartData: [
        {
          name: period === "month" ? "Mensual" : "Trimestral",
          "IVA Neto": positiveIva,
          IRPF: periodData.irpf,
          "Seg. Social": periodData.seg_social,
        },
      ],
    }
  }, [period, periodData])

  return (
    <>
      <Card className="p-4 md:p-6 relative bg-zinc-900 border-amber-900/30 shadow-2xl overflow-hidden group min-w-0">
        <div className="absolute top-0 right-0 w-64 h-64 bg-amber-600/5 rounded-full blur-[80px] -mr-32 -mt-32 pointer-events-none transition-all duration-700 group-hover:bg-amber-600/10" />

        {/* Cabecera responsive (safe en 360px) */}
        <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3 mb-4 md:mb-6 relative z-10 min-w-0">
          <div className="min-w-0">
            <div className="flex items-center gap-2 min-w-0">
              <ShieldAlert className="w-4 h-4 md:w-5 md:h-5 text-amber-500 shrink-0" />
              <h3 className="text-base md:text-lg font-bold text-white truncate">Obligaciones Fiscales</h3>
            </div>
            <p className="text-xs md:text-sm text-zinc-400 mt-1">Proyección real basada en TPV y Ledger</p>
          </div>

          <div className="flex items-center justify-between sm:justify-end gap-2 shrink-0 min-w-0">
            <div className="flex bg-black/40 p-1 rounded-lg border border-white/5 shadow-inner shrink-0">
              <button
                type="button"
                onClick={() => setPeriod("month")}
                className={`px-2.5 py-1 text-xs font-medium rounded-md transition-all whitespace-nowrap ${
                  period === "month"
                    ? "bg-zinc-800 text-white shadow-sm border border-white/5"
                    : "text-zinc-500 hover:text-zinc-300"
                }`}
              >
                Mensual
              </button>
              <button
                type="button"
                onClick={() => setPeriod("quarter")}
                className={`px-2.5 py-1 text-xs font-medium rounded-md transition-all whitespace-nowrap ${
                  period === "quarter"
                    ? "bg-zinc-800 text-white shadow-sm border border-white/5"
                    : "text-zinc-500 hover:text-zinc-300"
                }`}
              >
                Trimestral
              </button>
            </div>

            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label="Configurar parámetros fiscales"
              onClick={() => setIsSettingsOpen(true)}
              className="bg-black/20 hover:bg-black/40 text-amber-500 rounded-lg hover:text-amber-400 border border-white/5 shadow-sm shrink-0 h-8 w-8"
            >
              <Settings className="w-4 h-4" />
            </Button>
          </div>
        </div>

        {/* KPI Principal */}
        <div className="mb-5 md:mb-6 relative z-10 min-w-0">
          <p className="text-xs md:text-sm font-medium text-amber-500/80 mb-1 uppercase tracking-wider">
            Total a Apartar
          </p>
          <div className="flex flex-wrap items-baseline gap-2">
            <span className="text-3xl md:text-4xl font-black text-transparent bg-clip-text bg-gradient-to-r from-amber-400 to-amber-200">
              {formatEur(totalDeuda)}€
            </span>
            <span className="text-[11px] md:text-xs text-zinc-500 font-medium">dinero de terceros</span>
          </div>
        </div>

        {!hasData ? (
          <div className="relative z-10 p-4 rounded-xl bg-black/35 border border-dashed border-white/10 space-y-3">
            <p className="text-xs md:text-sm text-zinc-300 font-medium">
              Sin facturas procesadas ni ventas TPV registradas en este periodo
            </p>
            <p className="text-[11px] md:text-xs text-zinc-500 leading-relaxed">
              Sube tus facturas de proveedor o conecta tu TPV para calcular tu IVA repercutido/soportado, IRPF y Seguridad Social con datos auditables.
            </p>
            <div className="flex flex-wrap gap-2 pt-1">
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => router.push("/scanner")}
                className="bg-zinc-900 border-white/10 hover:border-amber-500/40 text-zinc-200 hover:text-white text-xs h-8"
              >
                <Upload className="w-3.5 h-3.5 mr-1.5 text-amber-400" />
                Subir factura
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => setIsSettingsOpen(true)}
                className="text-amber-400 hover:text-amber-300 hover:bg-amber-500/10 text-xs h-8"
              >
                <SlidersHorizontal className="w-3.5 h-3.5 mr-1.5" />
                Configurar parámetros
              </Button>
            </div>
          </div>
        ) : (
          <>
            {/* Gráfico Apilado */}
            <div className="h-[100px] w-full mt-2 relative z-10 min-w-0">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  layout="vertical"
                  data={chartData}
                  margin={{ top: 0, right: 0, left: 0, bottom: 0 }}
                >
                  <XAxis type="number" hide />
                  <YAxis dataKey="name" type="category" hide />
                  <Tooltip
                    cursor={{ fill: "transparent" }}
                    contentStyle={{
                      backgroundColor: "#18181b",
                      border: "1px solid rgba(245, 158, 11, 0.2)",
                      borderRadius: "8px",
                      boxShadow: "0 10px 25px -5px rgba(0, 0, 0, 0.5)",
                    }}
                    itemStyle={{ color: "#fff", fontSize: "14px", fontWeight: "bold" }}
                    labelStyle={{ display: "none" }}
                    formatter={(value: number | undefined) => [`${formatEur(value ?? 0)}€`]}
                  />
                  <Legend
                    verticalAlign="bottom"
                    wrapperStyle={{ paddingTop: "20px", fontSize: "12px", color: "#a1a1aa" }}
                  />
                  <Bar dataKey="IVA Neto" stackId="a" fill="#0ea5e9" radius={[4, 0, 0, 4]} />
                  <Bar dataKey="IRPF" stackId="a" fill="#a855f7" />
                  <Bar dataKey="Seg. Social" stackId="a" fill="#f59e0b" radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>

            {/* Nota de IVA a compensar cuando soportado > repercutido */}
            {ivaNeto < 0 && (
              <div className="mt-3 px-3 py-2 rounded-lg bg-sky-500/10 border border-sky-500/20 relative z-10">
                <p className="text-[11px] md:text-xs text-sky-300 leading-relaxed">
                  Saldo de IVA a tu favor (a compensar):{" "}
                  <span className="font-semibold">{formatEur(ivaToCompensate)}€</span>. Tu IVA soportado en facturas procesadas supera al IVA repercutido en TPV.
                </p>
              </div>
            )}

            {/* Leyenda Explicativa de Triangulación */}
            <div className="mt-4 md:mt-5 p-3 md:p-4 bg-black/40 border border-white/5 rounded-xl relative z-10">
              <div className="flex items-start gap-2 md:gap-3">
                <BadgeInfo className="w-4 h-4 md:w-5 md:h-5 text-sky-400 mt-0.5 shrink-0" />
                <div className="min-w-0">
                  <p className="text-xs md:text-sm text-zinc-300 font-medium">Triangulación Real de IVA</p>
                  <p className="text-[11px] md:text-xs text-zinc-500 mt-1 leading-relaxed">
                    <span className="text-emerald-400 font-medium">{formatEur(ivaCobrado)}€</span> repercutidos en TPV/Cierres Z menos{" "}
                    <span className="text-rose-400 font-medium">{formatEur(ivaPagado)}€</span> soportados en facturas procesadas ({periodData?.invoice_count ?? 0} facturas · {periodData?.pos_count ?? 0} tickets).
                  </p>
                </div>
              </div>
            </div>
          </>
        )}

        {flags.cfoChat && (
          <div className="mt-4 pt-3 border-t border-white/5 relative z-10 flex justify-end">
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() =>
                openWithPrompt(
                  `Analiza mi proyección fiscal (${period === "month" ? "mensual" : "trimestral"}), IVA Modelo 303, IRPF, Seguridad Social y alertas Anti-HERMES activas.`,
                  { domain: "fiscal" }
                )
              }
              className="text-amber-300 hover:text-amber-200 hover:bg-amber-500/10 border border-amber-500/20 text-xs h-8 gap-1.5"
            >
              <Sparkles className="w-3.5 h-3.5 text-[#00FF66]" />
              Consultar al CFO IA
            </Button>
          </div>
        )}
      </Card>

      <FiscalSettingsModal
        isOpen={isSettingsOpen}
        onClose={() => setIsSettingsOpen(false)}
        config={activeConfig}
        onSaved={async () => {
          if (onConfigSaved) {
            await onConfigSaved()
          }
        }}
      />
    </>
  )
}
