"use client"

import Link from "next/link"
import { Suspense, useEffect, useRef, useState } from "react"
import { useRouter, useSearchParams } from "next/navigation"
import POSManager from "@/components/pos/POSManager"
import { Button } from "@/components/ui/button"
import { ArrowLeft, ArrowRight, Calculator, FileSpreadsheet } from "lucide-react"
import { ManualZCloseModal } from "@/features/finance/components/ManualZCloseModal"
import { SuspenseLoader } from "@/components/common/SuspenseLoader"
import { posApi } from "@/services/api"
import { usePOSStore } from "@/stores/posStore"
import { useAuthStore } from "@/stores/authStore"
import { resolveFeatureFlags } from "@/lib/featureFlags"
import { toast } from "sonner"

const POSTER_OAUTH_ERRORS: Record<string, string> = {
  invalid_state: "La sesión de autorización con Poster caducó o no es válida. Inténtalo de nuevo.",
  cache_unavailable: "El servicio de vinculación con Poster no está disponible temporalmente. Inténtalo de nuevo.",
  missing_params: "Poster no devolvió los parámetros de autorización requeridos.",
  invalid_account: "El identificador de cuenta de Poster recibido no es válido.",
  no_tenant: "No se encontró un restaurante asociado para completar la vinculación.",
  poster_not_configured: "La integración con Poster POS no está configurada en el servidor.",
  token_exchange_failed: "No se pudo completar el intercambio de credenciales con Poster POS.",
  invalid_response: "Poster POS devolvió una respuesta incompleta sin token de acceso.",
}

function ConnectTpvContent() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const user = useAuthStore((state) => state.user)
  const flags = resolveFeatureFlags(user)
  const setConnections = usePOSStore((state) => state.setConnections)
  const [isZModalOpen, setIsZModalOpen] = useState(false)
  const handledParamsRef = useRef<string | null>(null)

  useEffect(() => {
    const status = searchParams.get("status")
    const provider = searchParams.get("provider")
    const error = searchParams.get("error")

    if (!status && !error) return

    const callbackKey = `${status || ""}:${provider || ""}:${error || ""}`
    if (handledParamsRef.current === callbackKey) return
    handledParamsRef.current = callbackKey

    if (status === "success" && provider === "poster") {
      toast.success("Poster POS conectado correctamente")
      if (flags.posIntegration) {
        posApi.getConnections().then(setConnections).catch(() => {})
      }
      router.replace("/connect-tpv")
      return
    }

    if (error) {
      const description = Object.hasOwn(POSTER_OAUTH_ERRORS, error)
        ? POSTER_OAUTH_ERRORS[error]
        : "Se produjo un error inesperado durante la autorización con Poster POS. Inténtalo de nuevo."
      toast.error("No se pudo conectar Poster POS", {
        description,
      })
      router.replace("/connect-tpv")
    }
  }, [searchParams, router, setConnections, flags.posIntegration])

  return (
    <div className="min-h-screen bg-background py-2 sm:p-4 md:p-8 flex flex-col">
      <header className="mb-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <Button variant="ghost" size="icon" className="rounded-full" onClick={() => router.back()}>
            <ArrowLeft className="w-5 h-5" />
          </Button>
          <div>
            <h1 className="text-xl md:text-2xl font-bold bg-gradient-to-r from-violet-400 to-violet-200 bg-clip-text text-transparent">
              Integración de TPVs y Cobros
            </h1>
            <p className="text-xs md:text-sm text-muted-foreground">
              Conecta tu software de punto de venta (Ágora, Redsys, Square, Lightspeed, Poster POS) para sincronización automática
            </p>
          </div>
        </div>

        <Button 
          onClick={() => setIsZModalOpen(true)} 
          variant="outline" 
          className="border-violet-500/30 bg-violet-500/10 hover:bg-violet-500/20 text-violet-300 gap-2 h-10 px-4 rounded-xl text-xs font-semibold shrink-0 self-start sm:self-auto"
        >
          <Calculator className="w-4 h-4" />
          Cierre Z Manual
        </Button>
      </header>
      
      <main className="flex-1 max-w-6xl mx-auto w-full space-y-5">
        <div className="rounded-2xl border border-[#00FF66]/25 bg-emerald-950/20 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-lg bg-[#00FF66]/15 text-[#00FF66] shrink-0">
              <FileSpreadsheet className="w-4 h-4" />
            </div>
            <p className="text-xs text-zinc-300">
              <strong className="text-white">¿Aún no quieres vincular tu TPV?</strong>{' '}
              Carga tus últimos 3 meses manualmente en 3 min (web o Excel) para desbloquear tu CFO hoy.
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

        {flags.posIntegration ? (
          <POSManager />
        ) : (
          <div className="rounded-2xl border border-white/10 bg-zinc-950/70 p-6 text-center space-y-3">
            <h2 className="text-base font-bold text-white">Integración automática con TPV próximamente</h2>
            <p className="text-xs text-zinc-400 max-w-lg mx-auto leading-relaxed">
              Durante la Beta Cerrada puedes registrar tus ventas diarias al instante con el botón{" "}
              <strong className="text-white">Cierre Z Manual</strong> de arriba o desde el menú{" "}
              <strong className="text-white">+</strong>.
            </p>
          </div>
        )}
      </main>

      <ManualZCloseModal 
        isOpen={isZModalOpen} 
        onClose={() => setIsZModalOpen(false)} 
      />
    </div>
  )
}

export default function ConnectTpvPage() {
  return (
    <Suspense fallback={<SuspenseLoader />}>
      <ConnectTpvContent />
    </Suspense>
  )
}
