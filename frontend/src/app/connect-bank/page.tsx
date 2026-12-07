"use client"

import { useCallback, useEffect, useState } from "react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { AnimatePresence, motion } from "framer-motion"
import {
  ArrowLeft,
  ArrowRight,
  Building2,
  Clock,
  FileSpreadsheet,
  Loader2,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
} from "lucide-react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Dialog } from "@/components/ui/dialog"
import { BankCardsSkeleton } from "@/components/ui"
import type { Bank } from "@/services/api"
import { api } from "@/services/apiGateway"
import { useAuthStore } from "@/stores/authStore"
import { usePlaidIntegration } from "@/hooks/usePlaidIntegration"
import { resolveFeatureFlags } from "@/lib/featureFlags"

function formatSyncDate(isoDate?: string | null): string | null {
  if (!isoDate) return null
  const date = new Date(isoDate)
  if (Number.isNaN(date.getTime())) return null
  return date.toLocaleString("es-ES", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  })
}

export default function ConnectBankPage() {
  const router = useRouter()
  const [banks, setBanks] = useState<Bank[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [isActionLoading, setIsActionLoading] = useState<string | null>(null)
  const [isSyncing, setIsSyncing] = useState<string | null>(null)
  const [bankToDisconnect, setBankToDisconnect] = useState<Bank | null>(null)

  const { setBankConnected, user } = useAuthStore()
  const flags = resolveFeatureFlags(user)

  const loadBanks = useCallback(async () => {
    if (!flags.openBanking) {
      setIsLoading(false)
      return
    }
    try {
      const response = await api.getBankingConnections()
      const activeBanks = response.filter(
        (b) => b.is_active !== false && (b.status || "").toLowerCase() !== "disconnected"
      )
      setBanks(activeBanks)
      setBankConnected(activeBanks.length > 0)
    } catch {
      toast.error("No se pudieron cargar las conexiones bancarias", {
        description: "Comprueba tu conexión o vuelve a intentar en unos momentos.",
      })
    } finally {
      setIsLoading(false)
    }
  }, [flags.openBanking, setBankConnected])

  const { connectBank, isConnecting } = usePlaidIntegration({
    autoInit: false,
    provider: "PLAID",
    onSuccess: loadBanks,
  })

  useEffect(() => {
    void loadBanks()
  }, [loadBanks])

  if (!flags.openBanking) {
    return (
      <div className="min-h-screen bg-[#09090B] text-white flex items-center justify-center p-4">
        <div className="max-w-md w-full rounded-2xl border border-white/10 bg-zinc-950/90 p-6 text-center space-y-4">
          <div className="mx-auto w-12 h-12 rounded-xl bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center text-emerald-400">
            <Building2 className="w-6 h-6" />
          </div>
          <h1 className="text-lg font-bold">Open Banking PSD2 Próximamente</h1>
          <p className="text-xs text-zinc-400 leading-relaxed">
            La sincronización bancaria automática se habilitará tras la Beta Cerrada. Mientras tanto puedes registrar tus saldos manualmente desde el botón <strong className="text-white">+</strong> y subir facturas con Escáner IA.
          </p>
          <Button onClick={() => router.replace("/")} className="w-full bg-[#00FF66] text-black hover:bg-[#00d957] font-bold">
            Volver al Dashboard
          </Button>
        </div>
      </div>
    )
  }

  const handleConnectPlaid = async () => {
    try {
      await connectBank({ provider: "PLAID" })
    } catch {
      /* toast ya mostrado en usePlaidIntegration */
    }
  }

  const handleConfirmDisconnect = async () => {
    if (!bankToDisconnect) return
    const target = bankToDisconnect
    setIsActionLoading(target.id)
    try {
      await api.disconnectBank(target.id)
      toast.success("Conexión bancaria revocada y datos purgados", {
        description:
          "Las credenciales han sido invalidadas permanentemente en Plaid y eliminadas del sistema central.",
      })
      setBankToDisconnect(null)
      await loadBanks()
    } catch (err: unknown) {
      toast.error("Fallo al revocar conexión. Inténtalo de nuevo.", {
        description:
          err instanceof Error ? err.message : "Inténtalo de nuevo en unos instantes.",
      })
    } finally {
      setIsActionLoading(null)
    }
  }

  const handleForceSync = async (e: React.MouseEvent, bank: Bank) => {
    e.stopPropagation()
    setIsSyncing(bank.id)
    try {
      const result = await api.forceSyncBank(bank.id)
      const count = result?.details?.added ?? 0
      toast.success("Sincronización completada. Movimientos actualizados en la base de datos.", {
        description:
          count > 0 ? `${count} nuevos movimientos sincronizados.` : "Tu cuenta ya está al día.",
      })
      await loadBanks()
    } catch (err: unknown) {
      toast.error("Error en la sincronización con la entidad.", {
        description: err instanceof Error ? err.message : "Inténtalo de nuevo más tarde.",
      })
    } finally {
      setIsSyncing(null)
    }
  }

  return (
    <div className="min-h-screen bg-[#09090B] py-4 sm:p-6 flex flex-col max-w-4xl mx-auto">
      <header className="mb-8 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <Button
            type="button"
            variant="ghost"
            size="icon"
            onClick={() => router.push("/config")}
            className="rounded-full border border-zinc-800 bg-zinc-950 hover:bg-zinc-900"
            aria-label="Volver a configuración"
          >
            <ArrowLeft className="w-5 h-5" />
          </Button>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl sm:text-2xl font-bold text-white tracking-tight">
                Conexión Bancaria
              </h1>
              <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-semibold uppercase tracking-wider bg-[#7C3AED]/15 text-violet-300 border border-[#7C3AED]/30">
                <ShieldCheck className="w-3 h-3 text-[#00FF66]" />
                Open Banking · Plaid
              </span>
            </div>
            <p className="text-xs sm:text-sm text-zinc-400 mt-0.5">
              Gestiona tus cuentas vinculadas para conciliación IA en tiempo real
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
          <Button
            type="button"
            onClick={() => void handleConnectPlaid()}
            disabled={isConnecting}
            className="bg-[#00FF66] hover:bg-[#00d957] text-black font-bold rounded-xl text-xs h-9 px-4 shadow-[0_0_20px_rgba(0,255,102,0.18)]"
          >
            {isConnecting ? (
              <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" />
            ) : (
              <Plus className="w-3.5 h-3.5 mr-1.5" />
            )}
            Conectar Banco con Plaid
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => router.push("/config")}
            className="bg-zinc-950 border-zinc-800 hover:bg-zinc-900 text-zinc-300 h-9"
          >
            Volver al Directorio
          </Button>
        </div>
      </header>

      <main className="flex-1">
        <div className="space-y-6">
          <div className="rounded-2xl border border-[#00FF66]/25 bg-emerald-950/20 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="p-2 rounded-lg bg-[#00FF66]/15 text-[#00FF66] shrink-0">
                <FileSpreadsheet className="w-4 h-4" />
              </div>
              <p className="text-xs text-zinc-300">
                <strong className="text-white">¿Aún no quieres vincular tu banco?</strong>{" "}
                Carga tus últimos 3 meses manualmente en 3 min (web o Excel) y activa el CFO hoy.
              </p>
            </div>
            <Link
              href="/finance/baseline"
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#00FF66] hover:bg-[#00d957] text-black text-xs font-bold shrink-0 transition-colors"
            >
              Carga manual 3M
              <ArrowRight className="w-3.5 h-3.5" />
            </Link>
          </div>

          {isLoading ? (
            <BankCardsSkeleton count={3} />
          ) : banks.length === 0 ? (
            <div className="p-10 border border-dashed border-zinc-800 rounded-2xl flex flex-col items-center justify-center text-center bg-zinc-900/30">
              <div className="bg-zinc-800/50 p-4 rounded-xl mb-4 border border-zinc-700/50">
                <Building2 className="w-10 h-10 text-zinc-400" />
              </div>
              <h3 className="text-lg font-medium text-white mb-2">Sin Entidades Vinculadas</h3>
              <p className="text-zinc-400 max-w-md text-sm mb-6">
                Protege tu liquidez puente conectando tu banco en segundos mediante Plaid Link. La IA detectará transacciones fantasma automáticamente.
              </p>
              <Button
                type="button"
                onClick={() => void handleConnectPlaid()}
                disabled={isConnecting}
                className="bg-[#00FF66] hover:bg-[#00d957] text-black font-bold rounded-xl px-6 h-11 shadow-[0_0_24px_rgba(0,255,102,0.2)]"
              >
                {isConnecting ? (
                  <>
                    <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                    Conectando con Plaid...
                  </>
                ) : (
                  "Conectar tu banco con Plaid"
                )}
              </Button>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              <AnimatePresence>
                {banks.map((bank) => {
                  const displayName =
                    bank.institution_name || bank.name || bank.institution_id || "Entidad Bancaria"
                  const formattedSync = formatSyncDate(bank.last_sync)
                  const normalizedStatus = (bank.status || "").toLowerCase()
                  const isHealthy =
                    normalizedStatus === "linked" ||
                    normalizedStatus === "active" ||
                    normalizedStatus === ""
                  const isExpired = normalizedStatus === "expired"
                  const isPending = normalizedStatus === "pending"
                  const statusLabel = isHealthy
                    ? "Activo"
                    : isPending
                      ? "Pendiente"
                      : isExpired
                        ? "Caducado"
                        : "Requiere atención"

                  return (
                    <motion.div
                      key={bank.id}
                      layout
                      initial={{ opacity: 0, scale: 0.95 }}
                      animate={{ opacity: 1, scale: 1 }}
                      exit={{ opacity: 0, scale: 0.9, filter: "blur(4px)" }}
                      transition={{ duration: 0.2 }}
                      className="group relative flex flex-col items-center justify-center p-6 rounded-2xl border border-zinc-800/50 bg-zinc-900 hover:border-zinc-700/80 transition-all duration-300 overflow-hidden"
                    >
                      {/* Indicador de Estado */}
                      <div className="absolute top-4 left-4 flex items-center gap-2">
                        <div className="relative flex h-2.5 w-2.5">
                          {isHealthy && (
                            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
                          )}
                          <span
                            className={`relative inline-flex rounded-full h-2.5 w-2.5 ${
                              isHealthy
                                ? "bg-emerald-500"
                                : isPending
                                  ? "bg-amber-400"
                                  : "bg-red-500"
                            }`}
                          />
                        </div>
                        <span
                          className={`text-[10px] font-medium uppercase tracking-wider ${
                            isHealthy
                              ? "text-emerald-500"
                              : isPending
                                ? "text-amber-400"
                                : "text-red-400"
                          }`}
                        >
                          {statusLabel}
                        </span>
                      </div>

                      {/* Botón Sincronizar Mimetizado */}
                      <button
                        type="button"
                        onClick={(e) => void handleForceSync(e, bank)}
                        disabled={isSyncing === bank.id}
                        className="absolute top-3 right-12 p-2 rounded-lg text-zinc-500 hover:text-emerald-400 hover:bg-emerald-400/10 transition-colors disabled:opacity-50"
                        title="Forzar Sincronización"
                        aria-label={`Forzar sincronización de ${displayName}`}
                      >
                        <RefreshCw
                          className={`w-4 h-4 ${isSyncing === bank.id ? "animate-spin" : ""}`}
                        />
                      </button>

                      {/* Botón Revocar Mimetizado */}
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation()
                          setBankToDisconnect(bank)
                        }}
                        disabled={isActionLoading === bank.id}
                        className="absolute top-3 right-3 p-2 rounded-lg text-zinc-500 hover:text-red-500 hover:bg-red-500/10 transition-colors disabled:opacity-50"
                        title="Revocar Conexión"
                        aria-label={`Revocar conexión de ${displayName}`}
                      >
                        {isActionLoading === bank.id ? (
                          <Loader2 className="w-4 h-4 animate-spin" />
                        ) : (
                          <Trash2 className="w-4 h-4" />
                        )}
                      </button>

                      <div className="bg-zinc-800/50 p-4 rounded-xl mb-4 mt-6 border border-zinc-700/50">
                        <Building2 className="w-8 h-8 text-zinc-300" />
                      </div>
                      <span className="font-semibold text-zinc-100 text-lg text-center">
                        {displayName}
                      </span>
                      <span className="text-zinc-500 text-xs mt-1">
                        Conexión Encriptada P2P · Plaid
                      </span>
                      {formattedSync && (
                        <span className="inline-flex items-center gap-1 text-[11px] text-zinc-500 mt-3">
                          <Clock className="w-3 h-3" />
                          {formattedSync}
                        </span>
                      )}
                      {!isHealthy && !isPending && (
                        <Button
                          type="button"
                          size="sm"
                          onClick={() => void handleConnectPlaid()}
                          disabled={isConnecting}
                          className="mt-4 h-8 px-3 text-xs font-semibold bg-[#7C3AED] hover:bg-[#6D28D9] text-white rounded-lg"
                        >
                          Reconectar con Plaid
                        </Button>
                      )}
                    </motion.div>
                  )
                })}
              </AnimatePresence>
            </div>
          )}
        </div>
      </main>

      <Dialog
        isOpen={Boolean(bankToDisconnect)}
        onClose={() => {
          if (!isActionLoading) setBankToDisconnect(null)
        }}
        title="Revocar conexión bancaria"
      >
        <div className="space-y-4">
          <p className="text-sm text-zinc-300">
            ¿Estás seguro de que deseas desconectar{" "}
            <strong className="text-white">
              {bankToDisconnect?.institution_name ||
                bankToDisconnect?.name ||
                "esta entidad"}
            </strong>
            ? Esta acción purgará las credenciales y desvinculará Plaid de forma irreversible.
          </p>
          <div className="flex justify-end gap-3 pt-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => setBankToDisconnect(null)}
              disabled={Boolean(isActionLoading)}
              className="border-zinc-700 bg-zinc-900 text-zinc-200 hover:bg-zinc-800"
            >
              Cancelar
            </Button>
            <Button
              type="button"
              onClick={() => void handleConfirmDisconnect()}
              disabled={Boolean(isActionLoading)}
              className="bg-[#EF4444] hover:bg-red-600 text-white font-semibold"
            >
              {isActionLoading ? (
                <>
                  <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                  Revocando...
                </>
              ) : (
                "Confirmar desconexión"
              )}
            </Button>
          </div>
        </div>
      </Dialog>
    </div>
  )
}
