"use client"

import { Suspense } from "react"
import Link from "next/link"
import { useSearchParams } from "next/navigation"
import {
  AlertTriangle,
  FileSpreadsheet,
  Loader2,
  RefreshCw,
} from "lucide-react"

const OAUTH_ERROR_MESSAGES: Record<string, string> = {
  access_denied:
    "Has cancelado la autorización en tu banco o no se concedieron los permisos requeridos.",
  user_cancelled:
    "La vinculación bancaria fue cancelada antes de completar la autorización.",
  expired:
    "La sesión de autorización bancaria ha expirado. Vuelve a iniciar la vinculación desde tu panel.",
  temporarily_unavailable:
    "La entidad bancaria no está disponible temporalmente. Inténtalo de nuevo en unos minutos.",
  server_error:
    "El proveedor Open Banking devolvió un error temporal durante la autorización.",
}

function BankingCallbackInner({ errorParam }: { errorParam: string }) {
  const effectiveMessage = errorParam
    ? Object.hasOwn(OAUTH_ERROR_MESSAGES, errorParam)
      ? OAUTH_ERROR_MESSAGES[errorParam]
      : "La entidad bancaria devolvió un error al autorizar el acceso."
    : "La vinculación bancaria mediante redirección externa ha sido reemplazada por Plaid Link directo desde tu panel de bancos."

  return (
    <div className="min-h-[75vh] bg-[#09090B] flex items-center justify-center px-4 py-10">
      <div className="w-full max-w-lg rounded-2xl border border-zinc-800/80 bg-zinc-950/90 p-6 sm:p-8 shadow-2xl relative overflow-hidden">
        <div className="pointer-events-none absolute -top-24 left-1/2 -translate-x-1/2 w-72 h-44 rounded-full blur-[90px] opacity-25 bg-[#7C3AED]" />

        <div className="relative z-10 flex flex-col items-center text-center">
          <div className="w-16 h-16 rounded-2xl bg-[#EF4444]/15 border border-[#EF4444]/40 flex items-center justify-center mb-6 shadow-[0_0_25px_rgba(239,68,68,0.2)]">
            <AlertTriangle className="w-8 h-8 text-[#EF4444]" />
          </div>
          <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] font-semibold uppercase tracking-wider bg-[#7C3AED]/15 text-violet-300 border border-[#7C3AED]/30 mb-3">
            Open Banking · Plaid Link
          </span>
          <h1 className="text-xl sm:text-2xl font-bold text-white mb-2">
            Conecta tu banco con Plaid Link
          </h1>
          <p className="text-sm text-zinc-300 max-w-md mb-6">{effectiveMessage}</p>

          <div className="flex flex-col sm:flex-row gap-3 w-full">
            <Link
              href="/connect-bank"
              className="flex-1 inline-flex items-center justify-center gap-2 bg-[#7C3AED] hover:bg-[#6D28D9] text-white font-semibold rounded-xl h-11 px-4 text-sm transition-colors"
            >
              <RefreshCw className="w-4 h-4" />
              Ir a Conectar Banco
            </Link>
            <Link
              href="/finance/baseline"
              className="flex-1 inline-flex items-center justify-center gap-2 border border-zinc-700 bg-zinc-900 hover:bg-zinc-800 text-zinc-200 font-medium rounded-xl h-11 px-4 text-sm transition-colors"
            >
              <FileSpreadsheet className="w-4 h-4 text-[#00FF66]" />
              Carga manual 3M
            </Link>
          </div>
        </div>
      </div>
    </div>
  )
}

function BankingCallbackContent() {
  const searchParams = useSearchParams()
  const errorParam = searchParams.get("error")?.trim() || ""

  return <BankingCallbackInner key={errorParam} errorParam={errorParam} />
}

function BankingCallbackFallback() {
  return (
    <div className="min-h-[75vh] bg-[#09090B] flex items-center justify-center px-4 py-10">
      <div className="w-full max-w-lg rounded-2xl border border-zinc-800/80 bg-zinc-950/90 p-8 flex flex-col items-center text-center">
        <div className="w-16 h-16 rounded-2xl bg-[#7C3AED]/15 border border-[#7C3AED]/40 flex items-center justify-center mb-6">
          <Loader2 className="w-8 h-8 text-[#7C3AED] animate-spin" />
        </div>
        <h1 className="text-xl font-bold text-white mb-2">
          Inicializando verificación bancaria
        </h1>
        <p className="text-sm text-zinc-400">
          Preparando la conexión segura con Plaid Link...
        </p>
      </div>
    </div>
  )
}

export function BankingCallbackView() {
  return (
    <Suspense fallback={<BankingCallbackFallback />}>
      <BankingCallbackContent />
    </Suspense>
  )
}
