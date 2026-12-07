"use client"

import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { Button } from "@/components/ui/button"
import {
  Bell,
  Store,
  Rocket,
  CheckCircle2,
  DatabaseZap as DatabaseIcon,
  Landmark,
  MonitorSpeaker,
  ChevronRight,
  Zap,
  Shield,
  Smartphone,
  Fingerprint,
  ShieldCheck,
  Loader2,
  Trash2,
  Pencil,
} from "lucide-react"
import Link from "next/link"
import { useState, useEffect } from "react"
import { api } from "@/services/apiGateway"
import { useConfigStore } from "@/stores/useConfigStore"
import { useAuthStore } from "@/stores/authStore"
import { authApi, webauthnService, WebAuthnCredentialItem } from "@/features/auth"
import { computeBetaRemainingDays, isBetaFounderUser, resolveFeatureFlags } from "@/lib/featureFlags"
import { StreakCalendar } from "@/features/gamification/components/StreakCalendar"
import { BadgesGallery } from "@/features/gamification/components/BadgesGallery"
import { SettingsModal } from "@/components/layout/SettingsModal"
import { toast } from "sonner"

export default function ConfigPage() {
  const {
    cfoAlerts,
    fiscalAlerts,
    wasteAlerts,
    autoSyncTPV,
    setCfoAlerts,
    setFiscalAlerts,
    setWasteAlerts,
    setAutoSyncTPV,
  } = useConfigStore()
  const accessToken = useAuthStore((state) => state.accessToken)
  const user = useAuthStore((state) => state.user)

  const [restaurantName, setRestaurantName] = useState(user?.restaurant?.name || "Mi Restaurante")
  const [restaurantCif, setRestaurantCif] = useState(user?.restaurant?.tax_id || "")
  const [isSettingsOpen, setIsSettingsOpen] = useState(false)
  const [passkeyLoading, setPasskeyLoading] = useState(false)
  const [credentials, setCredentials] = useState<WebAuthnCredentialItem[]>([])

  const flags = resolveFeatureFlags(user)
  const isBetaFounder = isBetaFounderUser(user)
  const betaDaysLeft = computeBetaRemainingDays(user?.beta_expires_at)
  const betaLimit = user?.beta_monthly_invoice_limit ?? 150
  const effectivePlan = (user?.subscription_plan || "BASIC").toUpperCase()
  const isEnterprise = effectivePlan === "ENTERPRISE"
  const isProActive = Boolean(
    user?.is_pro || effectivePlan === "PRO" || effectivePlan === "ENTERPRISE"
  )

  useEffect(() => {
    if (!accessToken) return
    let ignore = false
    const fetchRestaurant = async () => {
      const [restRes, profileRes] = await Promise.allSettled([
        api.getRestaurant(),
        api.getProfile(),
      ])
      if (ignore) return

      const profile = profileRes.status === "fulfilled" ? profileRes.value : null
      const rest = restRes.status === "fulfilled" ? restRes.value : null
      const currentUser = useAuthStore.getState().user
      const expectedRestId = profile?.restaurant_id ?? currentUser?.restaurant_id ?? null

      const validRest =
        rest && (!expectedRestId || rest.id === expectedRestId) ? rest : null

      if (profile) {
        const mergedProfile = currentUser ? { ...currentUser, ...profile } : { ...profile }
        useAuthStore.getState().setUser(mergedProfile)
      }

      const resolvedRest = profile?.restaurant ?? validRest ?? currentUser?.restaurant ?? null
      setRestaurantName(resolvedRest?.name || "Mi Restaurante")
      setRestaurantCif(resolvedRest?.tax_id || "")
    }

    void fetchRestaurant()
    window.addEventListener("profileUpdated", fetchRestaurant)
    return () => {
      ignore = true
      window.removeEventListener("profileUpdated", fetchRestaurant)
    }
  }, [accessToken, user?.id])

  useEffect(() => {
    if (!accessToken) return
    let ignore = false
    authApi
      .getWebAuthnCredentials()
      .then((list) => {
        if (!ignore) setCredentials(Array.isArray(list) ? list : [])
      })
      .catch(() => {})
    return () => {
      ignore = true
    }
  }, [accessToken])

  const handleRegisterPasskey = async () => {
    if (!accessToken) {
      toast.error("Sesión no encontrada")
      return
    }
    setPasskeyLoading(true)
    try {
      await webauthnService.registerPasskey()
      toast.success("Dispositivo vinculado correctamente con Passkey")
      const list = await authApi.getWebAuthnCredentials()
      setCredentials(Array.isArray(list) ? list : [])
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Error al registrar passkey"
      toast.error(msg)
    } finally {
      setPasskeyLoading(false)
    }
  }

  const handleDeletePasskey = async (id: number) => {
    if (!accessToken) return
    try {
      await authApi.deleteWebAuthnCredential(undefined, id)
      toast.success("Dispositivo desvinculado")
      setCredentials((prev) => prev.filter((c) => c.id !== id))
    } catch {
      toast.error("No se pudo desvincular el dispositivo")
    }
  }

  return (
    <div className="container mx-auto py-2 sm:p-4 md:p-6 space-y-8 max-w-4xl pb-24">
      <header>
        <h1 className="text-2xl md:text-3xl font-bold tracking-tight bg-gradient-to-r from-white to-white/60 bg-clip-text text-transparent">
          Configuraci&oacute;n
        </h1>
        <p className="text-muted-foreground mt-1">
          Gestiona tu restaurante, licencia, integraciones, seguridad y preferencias.
        </p>
      </header>

      <div className="grid gap-6">
        {/* Perfil del Restaurante */}
        <Card className="p-4 sm:p-6 bg-white/5 border-white/5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/5 pb-4">
            <div className="flex items-center gap-3">
              <div className="p-2 bg-primary/10 rounded-lg text-primary">
                <Store size={20} />
              </div>
              <h2 className="text-lg font-semibold">Perfil del Restaurante</h2>
            </div>
            {user?.role === "OWNER" || user?.role === "ADMIN_SIMBIONTE" ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setIsSettingsOpen(true)}
                className="border-white/10 bg-white/5 hover:bg-white/10 text-zinc-100 gap-2"
              >
                <Pencil className="w-3.5 h-3.5" />
                Editar Perfil
              </Button>
            ) : (
              <span className="text-xs text-muted-foreground">Solo lectura para Staff</span>
            )}
          </div>
          <div className="grid md:grid-cols-2 gap-4">
            <div className="space-y-2" suppressHydrationWarning>
              <label className="text-xs font-medium text-muted-foreground">Nombre Comercial</label>
              <Input value={restaurantName} readOnly disabled className="bg-black/20" />
            </div>
            <div className="space-y-2" suppressHydrationWarning>
              <label className="text-xs font-medium text-muted-foreground">CIF / NIF</label>
              <Input value={restaurantCif} readOnly disabled placeholder="Sin CIF registrado" className="bg-black/20" />
            </div>
            <div className="space-y-2" suppressHydrationWarning>
              <label className="text-xs font-medium text-muted-foreground">Propietario / Email</label>
              <Input
                value={
                  user?.full_name
                    ? `${user.full_name} (${user.email})`
                    : [user?.first_name, user?.last_name].filter(Boolean).join(" ")
                    ? `${[user?.first_name, user?.last_name].filter(Boolean).join(" ")} (${user?.email || ""})`
                    : user?.email || ""
                }
                readOnly
                disabled
                placeholder="Sin propietario registrado"
                className="bg-black/20"
              />
            </div>
            <div className="space-y-2" suppressHydrationWarning>
              <label className="text-xs font-medium text-muted-foreground">Tel&eacute;fono (WhatsApp)</label>
              <Input
                value={user?.phone || ""}
                readOnly
                disabled
                placeholder="Sin teléfono registrado"
                className="bg-black/20"
              />
            </div>
          </div>
        </Card>

        {/* Licencia / Simbionte PRO */}
        <Card className="p-4 sm:p-6 space-y-5 border-primary/20 bg-primary/5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <h2 className="text-xl font-bold flex items-center gap-2 text-white">
                <Zap size={22} className="text-[#00FF66]" />
                {isBetaFounder
                  ? "Beta Fundadores"
                  : isEnterprise
                    ? "Simbionte OPERACIONES / GRUPOS"
                    : "CFO PRO"}
                <span
                  className={`text-[10px] px-2.5 py-0.5 rounded-full uppercase tracking-wider font-bold border ${
                    isProActive
                      ? "bg-emerald-500/20 text-emerald-400 border-emerald-500/30"
                      : "bg-zinc-800 text-zinc-400 border-white/10"
                  }`}
                >
                  {isBetaFounder
                    ? "Beta Activa (60 días)"
                    : isProActive
                      ? isEnterprise
                        ? "Operaciones Activo"
                        : "CFO PRO Activo"
                      : "Plan Gratis"}
                </span>
              </h2>
              <p className="text-sm text-muted-foreground mt-1.5">
                {isBetaFounder
                  ? `Tienes acceso completo durante el Programa Beta Fundadores${betaDaysLeft !== null ? ` (${betaDaysLeft} días restantes)` : ""} para 1 CIF (1 Local), exportaciones CSV activas y hasta ${betaLimit} documentos OCR/mes.`
                  : isProActive
                    ? "Tienes acceso completo al CFO con IA, integraciones bancarias/TPV, 1 CIF (1 Local) y hasta 500 documentos OCR/mes (facturas y albaranes) en Plan CFO PRO."
                    : "Desbloquea Open Banking PSD2, conexión TPV, OCR de hasta 500 documentos OCR/mes (facturas y albaranes) para 1 CIF (1 Local) y alertas prescriptivas."}
              </p>
            </div>
            {flags.billingCheckout && (
              <Link href="/pricing" className="shrink-0">
                <Button className="w-full sm:w-auto font-bold h-11 px-6 bg-[#00FF66] text-black hover:bg-[#00cc52]">
                  {isProActive ? "Gestionar Licencia / Planes" : "Mejorar a Simbionte PRO"}
                </Button>
              </Link>
            )}
          </div>
        </Card>

        {/* Conectividad Section (Directorio de Centros de Mando) */}
        {(flags.openBanking || flags.posIntegration) && (
          <Card className="p-0 overflow-hidden bg-white/5 border-white/5">
            <div className="p-6 pb-2 border-b border-white/5">
              <h3 className="text-lg font-semibold flex items-center gap-2 text-zinc-100">
                <Landmark size={20} className="text-emerald-500" /> Integraciones Financieras
              </h3>
            </div>

            <div className="flex flex-col">
              {flags.openBanking && (
                <Link
                  href="/connect-bank"
                  className="flex items-center justify-between p-4 sm:p-6 bg-zinc-900/10 hover:bg-zinc-800/50 border-b border-white/5 transition-colors group"
                >
                  <div className="flex items-center gap-4">
                    <Landmark className="w-8 h-8 text-zinc-400 group-hover:text-emerald-400 transition-colors" />
                    <div>
                      <h4 className="text-md font-bold text-zinc-100">Gesti&oacute;n Bancaria</h4>
                      <p className="text-xs text-zinc-500 mt-0.5">Conecta y administra Open Banking</p>
                    </div>
                  </div>
                  <ChevronRight className="w-5 h-5 text-zinc-600 group-hover:text-emerald-500 transition-colors" />
                </Link>
              )}

              {flags.posIntegration && (
                <Link
                  href="/connect-tpv"
                  className="flex items-center justify-between p-4 sm:p-6 bg-zinc-900/10 hover:bg-zinc-800/50 transition-colors group"
                >
                  <div className="flex items-center gap-4">
                    <MonitorSpeaker className="w-8 h-8 text-zinc-400 group-hover:text-blue-400 transition-colors" />
                    <div>
                      <h4 className="text-md font-bold text-zinc-100">Sistemas TPV</h4>
                      <p className="text-xs text-zinc-500 mt-0.5">
                        Conecta &Aacute;gora, Redsys, Square, Lightspeed y Poster POS
                      </p>
                    </div>
                  </div>
                  <ChevronRight className="w-5 h-5 text-zinc-600 group-hover:text-blue-500 transition-colors" />
                </Link>
              )}
            </div>
          </Card>
        )}

        {/* Autenticación Biométrica (Passkeys) */}
        <Card className="p-4 sm:p-6 space-y-4 bg-white/5 border-white/5">
          <div className="flex items-center gap-3 border-b border-white/5 pb-4">
            <div className="p-2 bg-purple-500/10 rounded-lg text-purple-400">
              <Shield size={20} />
            </div>
            <h2 className="text-lg font-semibold">Seguridad y Autenticación Biométrica</h2>
          </div>

          <div className="space-y-4 p-4 rounded-xl bg-purple-950/20 border border-purple-500/20">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div className="space-y-0.5">
                <div className="font-medium text-zinc-100 flex items-center gap-2">
                  <Fingerprint className="w-4 h-4 text-purple-400" />
                  Autenticación Biométrica (Passkeys)
                </div>
                <div className="text-xs text-zinc-400">
                  Inicia sesión con la huella o FaceID de este dispositivo.
                </div>
              </div>
              <Button
                type="button"
                onClick={handleRegisterPasskey}
                disabled={passkeyLoading}
                className="bg-purple-600 hover:bg-purple-500 text-white font-medium text-xs h-9 px-4 rounded-lg flex items-center gap-2 shadow-md shadow-purple-900/30 shrink-0"
              >
                {passkeyLoading ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>Verificando...</span>
                  </>
                ) : (
                  <>
                    <ShieldCheck className="w-3.5 h-3.5" />
                    <span>Vincular Passkey</span>
                  </>
                )}
              </Button>
            </div>

            {credentials.length > 0 && (
              <div className="pt-3 border-t border-purple-500/10 space-y-2">
                <p className="text-[11px] font-semibold text-zinc-400 uppercase tracking-wider">
                  Dispositivos vinculados ({credentials.length})
                </p>
                <div className="space-y-1.5">
                  {credentials.map((cred) => (
                    <div
                      key={cred.id}
                      className="flex items-center justify-between p-2 rounded-lg bg-black/40 border border-white/5 text-xs"
                    >
                      <div className="flex items-center gap-2">
                        <Fingerprint className="w-3.5 h-3.5 text-zinc-400" />
                        <span className="text-zinc-300 font-mono text-[11px]">
                          Passkey #{cred.id} • {new Date(cred.created_at).toLocaleDateString()}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => handleDeletePasskey(cred.id)}
                        className="text-zinc-500 hover:text-red-400 transition-colors p-1"
                        title="Eliminar dispositivo"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </Card>

        {/* Preferencias y Alertas */}
        <Card className="p-4 sm:p-6 bg-white/5 border-white/5 space-y-4">
          <div className="flex items-center gap-3 border-b border-white/5 pb-4">
            <div className="p-2 bg-yellow-500/10 rounded-lg text-yellow-500">
              <Bell size={20} />
            </div>
            <h2 className="text-lg font-semibold">Preferencias y Alertas</h2>
          </div>
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div className="space-y-0.5">
                <div className="text-sm font-medium">Alertas del CFO</div>
                <div className="text-xs text-muted-foreground">
                  Recibir alertas de desviaciones al instante.
                </div>
              </div>
              <Switch checked={cfoAlerts} onCheckedChange={setCfoAlerts} />
            </div>
            <div className="flex items-center justify-between">
              <div className="space-y-0.5">
                <div className="text-sm font-medium">Alertas Fiscales / Modo Estricto (Anti-HERMES)</div>
                <div className="text-xs text-muted-foreground">
                  Alertas más estrictas ante anomalías de efectivo y facturación.
                </div>
              </div>
              <Switch checked={fiscalAlerts} onCheckedChange={setFiscalAlerts} />
            </div>
            <div className="flex items-center justify-between">
              <div className="space-y-0.5">
                <div className="text-sm font-medium">Avisos de Mermas</div>
                <div className="text-xs text-muted-foreground">
                  Notificaciones sobre pérdidas de inventario y caducidad.
                </div>
              </div>
              <Switch checked={wasteAlerts} onCheckedChange={setWasteAlerts} />
            </div>
            <div className="flex items-center justify-between pt-2 border-t border-white/5">
              <div className="space-y-0.5">
                <div className="text-sm font-medium flex items-center gap-2">
                  <Smartphone className="w-4 h-4 text-zinc-400" />
                  Modo Oscuro &ldquo;Premium&rdquo;
                </div>
                <div className="text-xs text-muted-foreground">
                  Tema optimizado para baja luminosidad.
                </div>
              </div>
              <Switch checked disabled />
            </div>
          </div>
        </Card>

        {/* Ingesta de Datos */}
        <Card className="p-4 sm:p-6 bg-white/5 border-white/5 space-y-4">
          <div className="flex items-center gap-3 border-b border-white/5 pb-4">
            <div className="p-2 bg-emerald-500/10 rounded-lg text-emerald-500">
              <DatabaseIcon size={20} />
            </div>
            <h2 className="text-lg font-semibold">Ingesta de Datos Inteligente</h2>
          </div>
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div className="space-y-0.5">
                <div className="font-medium">Sincronizaci&oacute;n Autom&aacute;tica TPV</div>
                <div className="text-sm text-muted-foreground max-w-sm">
                  Activa el <strong>Modo H&iacute;brido</strong>. La IA fusionar&aacute; datos del TPV con tus subidas manuales y eliminar&aacute; duplicados autom&aacute;ticamente.
                </div>
              </div>
              <Switch checked={autoSyncTPV} onCheckedChange={setAutoSyncTPV} />
            </div>

            <Link
              href="/finance/baseline"
              className="flex items-center justify-between pt-4 border-t border-white/5 group hover:opacity-90 transition-opacity"
            >
              <div className="space-y-0.5">
                <div className="font-medium text-white group-hover:text-[#00FF66] transition-colors">
                  Hist&oacute;rico Manual (3 Meses) &amp; Plantilla Excel
                </div>
                <div className="text-xs text-muted-foreground">
                  Carga o actualiza tus &uacute;ltimos 3 meses cerrados para recalibrar Prime Cost, Break-even y Hucha AEAT.
                </div>
              </div>
              <ChevronRight className="w-5 h-5 text-zinc-500 group-hover:text-[#00FF66] transition-colors shrink-0" />
            </Link>
          </div>
        </Card>

        {/* Gamificación */}
        <section className="space-y-6">
          <StreakCalendar />
          <BadgesGallery />
        </section>

        {/* Roadmap */}
        <Card className="p-4 sm:p-6 bg-white/5 border-white/5 space-y-4">
          <div className="flex items-center gap-3 border-b border-white/5 pb-4">
            <div className="p-2 bg-purple-500/10 rounded-lg text-purple-500">
              <Rocket size={20} />
            </div>
            <h2 className="text-lg font-semibold">Pr&oacute;ximas Actualizaciones</h2>
          </div>
          <div className="space-y-4">
            <div className="flex gap-3">
              <div className="mt-0.5 text-primary">
                <CheckCircle2 size={16} />
              </div>
              <div>
                <p className="text-sm font-medium">Ingesta de Facturas IA</p>
                <p className="text-xs text-muted-foreground">Beta p&uacute;blica disponible</p>
              </div>
            </div>
            <div className="flex gap-3 opacity-60">
              <div className="mt-0.5 text-muted-foreground">
                <div className="w-4 h-4 rounded-full border-2 border-muted-foreground/30"></div>
              </div>
              <div>
                <p className="text-sm font-medium">Integraci&oacute;n A3 / Sage</p>
                <p className="text-xs text-muted-foreground">En desarrollo (Q2 2026)</p>
              </div>
            </div>
            <div className="flex gap-3 opacity-60">
              <div className="mt-0.5 text-muted-foreground">
                <div className="w-4 h-4 rounded-full border-2 border-muted-foreground/30"></div>
              </div>
              <div>
                <p className="text-sm font-medium">Predicci&oacute;n Meteorol&oacute;gica</p>
                <p className="text-xs text-muted-foreground">Planificado</p>
              </div>
            </div>
          </div>
        </Card>
      </div>

      <SettingsModal isOpen={isSettingsOpen} onClose={() => setIsSettingsOpen(false)} />
    </div>
  )
}
