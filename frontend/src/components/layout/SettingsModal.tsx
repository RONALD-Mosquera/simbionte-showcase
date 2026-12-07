"use client"

import * as React from "react"
import { Dialog } from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { api, BillingApiError } from '@/services/apiGateway';
import { Loader2, Store, Lock, CreditCard, MessageCircle, Fingerprint, Trash2, ShieldCheck } from "lucide-react"
import { useAuthStore } from "@/stores/authStore"
import { useRouter } from "next/navigation"
import { webauthnService, authApi, WebAuthnCredentialItem } from "@/features/auth"
import { computeBetaRemainingDays, isBetaFounderUser, resolveFeatureFlags } from "@/lib/featureFlags"
import { toast } from "sonner"
interface SettingsModalProps {
  isOpen: boolean
  onClose: () => void
}

export function SettingsModal({ isOpen, onClose }: SettingsModalProps) {
  const router = useRouter()
  const [activeTab, setActiveTab] = React.useState<"profile" | "security" | "payment">("profile")
  const [loading, setLoading] = React.useState(false)
  const [message, setMessage] = React.useState({ type: "", text: "" })
  const { user, setUser, updateUserPhone, accessToken } = useAuthStore()

  const [restaurantData, setRestaurantData] = React.useState({ id: 0, name: "", tax_id: "", subscription_plan: "BASIC" })
  const [userData, setUserData] = React.useState({ first_name: "", last_name: "", email: "", phone: "" })
  const [profileBilling, setProfileBilling] = React.useState<{ isPro: boolean; plan?: string }>({ isPro: false })
  const [profileRole, setProfileRole] = React.useState<string | undefined>(undefined)
  const [passwordData, setPasswordData] = React.useState({ old_password: "", new_password: "", confirm_password: "" })
  const [passkeyLoading, setPasskeyLoading] = React.useState(false)
  const [credentials, setCredentials] = React.useState<WebAuthnCredentialItem[]>([])

  const effectiveRole = profileRole ?? user?.role
  const canManageRestaurant = effectiveRole === "OWNER" || effectiveRole === "ADMIN_SIMBIONTE"

  const handleClose = () => {
    setMessage({ type: "", text: "" })
    onClose()
  }

  const handleTabChange = (tab: "profile" | "security" | "payment") => {
    setMessage({ type: "", text: "" })
    setActiveTab(tab)
  }

  const fetchData = React.useCallback(async () => {
    try {
      const [restResult, profileResult] = await Promise.allSettled([
        api.getRestaurant(),
        api.getProfile(),
      ])

      const restaurant = restResult.status === 'fulfilled' ? restResult.value : null
      const profile = profileResult.status === 'fulfilled' ? profileResult.value : null

      if (!restaurant && !profile && restResult.status === 'rejected' && profileResult.status === 'rejected') {
        throw new Error('Failed to load profile and restaurant')
      }

      setMessage({ type: "", text: "" })

      const fallbackUser = useAuthStore.getState().user
      const expectedRestaurantId = profile?.restaurant_id ?? fallbackUser?.restaurant_id ?? null
      const validatedRestaurant =
        restaurant && (!expectedRestaurantId || restaurant.id === expectedRestaurantId)
          ? restaurant
          : null

      if (profile?.restaurant) {
        const restSource =
          validatedRestaurant && validatedRestaurant.id === profile.restaurant.id
            ? { ...profile.restaurant, ...validatedRestaurant }
            : profile.restaurant
        setRestaurantData({
          id: restSource.id,
          name: restSource.name,
          tax_id: restSource.tax_id || "",
          subscription_plan: restSource.subscription_plan || profile.subscription_plan || "BASIC",
        })
      } else if (validatedRestaurant) {
        setRestaurantData({
          id: validatedRestaurant.id,
          name: validatedRestaurant.name,
          tax_id: validatedRestaurant.tax_id || "",
          subscription_plan: validatedRestaurant.subscription_plan || profile?.subscription_plan || "BASIC",
        })
      } else if (fallbackUser?.restaurant) {
        setRestaurantData({
          id: fallbackUser.restaurant.id,
          name: fallbackUser.restaurant.name,
          tax_id: fallbackUser.restaurant.tax_id || "",
          subscription_plan: fallbackUser.restaurant.subscription_plan || fallbackUser.subscription_plan || "BASIC",
        })
      }

      if (profile) {
        setProfileRole(profile.role)
        setUserData({
          first_name: profile.first_name || "",
          last_name: profile.last_name || "",
          email: profile.email || fallbackUser?.email || "",
          phone: profile.phone || "",
        })
        setProfileBilling({
          isPro: Boolean(profile.is_pro),
          plan: profile.subscription_plan,
        })
        setUser(fallbackUser ? { ...fallbackUser, ...profile } : { ...profile })
      } else if (fallbackUser) {
        setProfileRole(fallbackUser.role)
        setUserData({
          first_name: fallbackUser.first_name || "",
          last_name: fallbackUser.last_name || "",
          email: fallbackUser.email || "",
          phone: fallbackUser.phone || "",
        })
        setProfileBilling({
          isPro: Boolean(fallbackUser.is_pro),
          plan: fallbackUser.subscription_plan,
        })
      }
    } catch {
      const fallbackUser = useAuthStore.getState().user
      if (fallbackUser) {
        setProfileRole(fallbackUser.role)
        setUserData((prev) => ({
          first_name: prev.first_name || fallbackUser.first_name || "",
          last_name: prev.last_name || fallbackUser.last_name || "",
          email: prev.email || fallbackUser.email || "",
          phone: prev.phone || fallbackUser.phone || "",
        }))
      }
      setMessage({ type: "error", text: "No se pudieron cargar los datos del perfil y restaurante." })
    }
  }, [setUser])

  React.useEffect(() => {
    if (isOpen) {
      void fetchData()
    }
  }, [isOpen, fetchData])

  React.useEffect(() => {
    if (isOpen && activeTab === "security" && accessToken) {
      authApi.getWebAuthnCredentials().then(setCredentials).catch(() => {})
    }
  }, [isOpen, activeTab, accessToken])

  const handleRegisterPasskey = async () => {
    if (!accessToken) return
    setPasskeyLoading(true)
    try {
      await webauthnService.registerPasskey()
      toast.success('Dispositivo vinculado correctamente con Passkey')
      const list = await authApi.getWebAuthnCredentials()
      setCredentials(list)
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Error al registrar passkey'
      toast.error(msg)
    } finally {
      setPasskeyLoading(false)
    }
  }

  const handleDeletePasskey = async (id: number) => {
    if (!accessToken) return
    try {
      await authApi.deleteWebAuthnCredential(undefined, id)
      toast.success('Dispositivo desvinculado')
      setCredentials((prev) => prev.filter((c) => c.id !== id))
    } catch {
      toast.error('No se pudo desvincular el dispositivo')
    }
  }

  const handleUpdateSettings = async (e: React.FormEvent) => {
    e.preventDefault()
    setLoading(true)
    setMessage({ type: "", text: "" })
    try {
      const normalizedTaxId = restaurantData.tax_id.trim() || null
      let savedRestaurant = useAuthStore.getState().user?.restaurant ?? null

      if (canManageRestaurant) {
        let currentId = restaurantData.id

        // Auto-recovery: Create a restaurant instead of throwing if ID is 0
        if (currentId === 0 || !currentId) {
          const newRestaurant = await api.createRestaurant({
            name: restaurantData.name || "Mi Restaurante",
            tax_id: normalizedTaxId,
          })
          if (newRestaurant && newRestaurant.id) {
            currentId = newRestaurant.id
            setRestaurantData((prev) => ({ ...prev, id: currentId }))
            savedRestaurant = newRestaurant
          }
        } else {
          const updatedRest = await api.updateRestaurant(currentId, {
            name: restaurantData.name,
            tax_id: normalizedTaxId,
          })
          savedRestaurant = updatedRest ?? (savedRestaurant
            ? {
                ...savedRestaurant,
                name: restaurantData.name,
                tax_id: normalizedTaxId,
              }
            : null)
        }
      }

      const updatedProfile = await api.updateProfile({
        first_name: userData.first_name,
        last_name: userData.last_name,
        phone: userData.phone,
      })

      const currentUser = useAuthStore.getState().user
      if (currentUser) {
        const mergedRestaurant = canManageRestaurant
          ? (updatedProfile?.restaurant ?? (currentUser.restaurant
              ? {
                  ...currentUser.restaurant,
                  name: restaurantData.name,
                  tax_id: normalizedTaxId,
                }
              : savedRestaurant))
          : (updatedProfile?.restaurant ?? currentUser.restaurant)

        setUser({
          ...currentUser,
          ...(updatedProfile && typeof updatedProfile === 'object' ? updatedProfile : {}),
          first_name: userData.first_name,
          last_name: userData.last_name,
          phone: userData.phone,
          restaurant_id:
            mergedRestaurant?.id ??
            updatedProfile?.restaurant_id ??
            currentUser.restaurant_id ??
            null,
          restaurant: mergedRestaurant,
        })
      }
      updateUserPhone(userData.phone)

      setMessage({ type: "success", text: "Configuración actualizada correctamente" })
      if (typeof window !== 'undefined') window.dispatchEvent(new Event('profileUpdated'))
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Error al conectar con el servidor"
      setMessage({ type: "error", text: msg })
    } finally {
      setLoading(false)
    }
  }

  const handleManageSubscription = async () => {
    setMessage({ type: "", text: "" })
    setLoading(true)
    try {
      const url = await api.getCustomerPortalUrl()
      if (url && url.startsWith("https://")) {
        window.open(url, "_blank", "noopener,noreferrer")
      } else {
        setMessage({ type: "error", text: "No se pudo obtener una URL segura para el portal." })
      }
    } catch (err: unknown) {
      if (err instanceof BillingApiError && (err.status === 400 || err.code === "missing_customer_id")) {
        setMessage({
          type: "info",
          text: "No existe un perfil de facturación en Lemon Squeezy asociado a esta cuenta todavía. Contrata o gestiona tu plan desde Ver Planes.",
        })
      } else {
        const msg = err instanceof Error && err.message ? err.message : "Error al acceder al portal de facturación."
        setMessage({ type: "error", text: msg })
      }
    } finally {
      setLoading(false)
    }
  }

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault()
    if (passwordData.new_password !== passwordData.confirm_password) {
      setMessage({ type: "error", text: "Las contraseñas no coinciden" })
      return
    }
    setLoading(true)
    setMessage({ type: "", text: "" })
    try {
      await api.changePassword({
        old_password: passwordData.old_password,
        new_password: passwordData.new_password,
      })
      setMessage({ type: "success", text: "Contraseña actualizada" })
      setPasswordData({ old_password: "", new_password: "", confirm_password: "" })
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Error al cambiar la contraseña"
      setMessage({ type: "error", text: msg })
    } finally {
      setLoading(false)
    }
  }

  const flags = resolveFeatureFlags(user)
  const isBetaFounder = isBetaFounderUser(user)
  const betaDaysLeft = computeBetaRemainingDays(user?.beta_expires_at)

  const effectivePlan = (
    user?.subscription_plan ||
    profileBilling.plan ||
    restaurantData.subscription_plan ||
    "BASIC"
  ).toUpperCase()
  const isEnterprise = effectivePlan === "ENTERPRISE"
  const isPro =
    Boolean(user?.is_pro || profileBilling.isPro) ||
    effectivePlan === "PRO" ||
    effectivePlan === "SIMBIONTE PRO"

  let planBadgeText = "Plan Gratis"
  let planBadgeColor = "text-zinc-400 bg-white/5 border-white/10"
  let planSubtitle = "Licencia Base"

  if (isBetaFounder) {
    planBadgeText = "Beta Fundadores"
    planBadgeColor = "text-[#00FF66] bg-[#00FF66]/10 border-[#00FF66]/20"
    planSubtitle = betaDaysLeft !== null ? `Acceso gratuito activo · ${betaDaysLeft} días restantes` : "Acceso gratuito activo (60 días)"
  } else if (isEnterprise) {
    planBadgeText = "Plan ENTERPRISE"
    planBadgeColor = "text-[#7C3AED] bg-[#7C3AED]/10 border-[#7C3AED]/20"
    planSubtitle = "Licencia Enterprise Activa"
  } else if (isPro) {
    planBadgeText = "Plan Simbionte PRO"
    planBadgeColor = "text-[#00FF66] bg-[#00FF66]/10 border-[#00FF66]/20"
    planSubtitle = "Renovación de Licencia: Activa"
  } else if (effectivePlan && effectivePlan !== "BASIC" && effectivePlan !== "FREE") {
    planBadgeText = `Plan ${effectivePlan}`
    planBadgeColor = "text-[#7C3AED] bg-[#7C3AED]/10 border-[#7C3AED]/20"
    planSubtitle = "Licencia Activa"
  }

  return (
    <Dialog 
      isOpen={isOpen} 
      onClose={handleClose} 
      title="Configuración"
    >
      <div className="flex flex-col md:flex-row gap-4 md:gap-6 mt-1 w-full min-w-0">
        {/* Sidebar Tabs */}
        <div className="w-full md:w-44 shrink-0 grid grid-cols-3 md:flex md:flex-col gap-1.5 md:gap-2 pb-3 md:pb-0 md:pr-4 border-b md:border-b-0 md:border-r border-white/5">
          <button
            type="button"
            onClick={() => handleTabChange("profile")}
            className={`flex items-center justify-center md:justify-start gap-1.5 sm:gap-2.5 px-2 sm:px-3 py-2 rounded-xl text-xs sm:text-sm font-medium transition-colors min-w-0 ${
              activeTab === "profile" ? "bg-primary text-white" : "text-muted-foreground hover:bg-white/5"
            }`}
          >
            <Store className="h-4 w-4 shrink-0" />
            <span className="truncate">Restaurante</span>
          </button>
          <button
            type="button"
            onClick={() => handleTabChange("security")}
            className={`flex items-center justify-center md:justify-start gap-1.5 sm:gap-2.5 px-2 sm:px-3 py-2 rounded-xl text-xs sm:text-sm font-medium transition-colors min-w-0 ${
              activeTab === "security" ? "bg-primary text-white" : "text-muted-foreground hover:bg-white/5"
            }`}
          >
            <Lock className="h-4 w-4 shrink-0" />
            <span className="truncate">Seguridad</span>
          </button>
          <button
            type="button"
            onClick={() => handleTabChange("payment")}
            className={`flex items-center justify-center md:justify-start gap-1.5 sm:gap-2.5 px-2 sm:px-3 py-2 rounded-xl text-xs sm:text-sm font-medium transition-colors min-w-0 ${
              activeTab === "payment" ? "bg-primary text-white" : "text-muted-foreground hover:bg-white/5"
            }`}
          >
            <CreditCard className="h-4 w-4 shrink-0" />
            <span className="truncate">Pagos</span>
          </button>
        </div>

        {/* Content Area */}
        <div className="flex-1 min-w-0 w-full md:min-h-[300px]">
          <p className="text-xs text-muted-foreground mb-4">
            {activeTab === "profile" && "Configura los detalles públicos de tu establecimiento."}
            {activeTab === "security" && "Mantén tu cuenta segura cambiando tu contraseña periódicamente."}
            {activeTab === "payment" && "Gestiona tus métodos de facturación y suscripción."}
          </p>

          {activeTab === "profile" && (
            <form onSubmit={handleUpdateSettings} className="space-y-4 animate-in fade-in slide-in-from-right-2 min-w-0">
              {/* Personal Information Section */}
              <div className="space-y-4 min-w-0">
                <h3 className="text-xs font-bold uppercase tracking-wider text-primary">Información Personal</h3>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 sm:gap-4">
                  <div className="space-y-2 min-w-0">
                    <label className="text-sm font-medium text-muted-foreground">Nombre</label>
                    <Input
                      value={userData.first_name}
                      onChange={(e) => setUserData({ ...userData, first_name: e.target.value })}
                      className="bg-white/5 border-white/5 h-10 text-sm w-full min-w-0"
                      placeholder="Tu nombre"
                    />
                  </div>
                  <div className="space-y-2 min-w-0">
                    <label className="text-sm font-medium text-muted-foreground">Apellidos</label>
                    <Input
                      value={userData.last_name}
                      onChange={(e) => setUserData({ ...userData, last_name: e.target.value })}
                      className="bg-white/5 border-white/5 h-10 text-sm w-full min-w-0"
                      placeholder="Tus apellidos"
                    />
                  </div>
                </div>
                
                <div className="space-y-2 min-w-0">
                  <label className="text-sm font-medium text-muted-foreground">Correo Electrónico</label>
                  <Input
                    type="email"
                    value={userData.email}
                    readOnly
                    disabled
                    className="bg-white/5 border-white/5 h-10 text-sm w-full min-w-0 text-zinc-400 cursor-not-allowed opacity-80"
                    placeholder="tu@email.com"
                  />
                  <p className="text-[10px] text-zinc-500">
                    El correo principal de acceso se gestiona a través de soporte de Simbionte.
                  </p>
                </div>

                <div className="space-y-2 min-w-0">
                  <label className="text-sm font-medium text-muted-foreground flex items-center gap-2">
                    <MessageCircle className="w-4 h-4 text-emerald-500 shrink-0" />
                    Teléfono (WhatsApp)
                  </label>
                  <Input
                    type="tel"
                    value={userData.phone}
                    onChange={(e) => setUserData({ ...userData, phone: e.target.value })}
                    className="bg-white/5 border-white/5 h-10 text-sm w-full min-w-0 focus-visible:ring-emerald-500"
                    placeholder="+34 600 000 000"
                  />
                  <p className="text-[10px] text-muted-foreground">
                    Se utilizará para Acciones Agénticas de pedidos y alertas nativas.
                  </p>
                </div>
              </div>

              {/* Restaurant Details Section */}
              <div className="space-y-4 pt-4 border-t border-white/5 min-w-0">
                <h3 className="text-xs font-bold uppercase tracking-wider text-primary">Detalles del Restaurante</h3>
                <div className="space-y-2 min-w-0">
                  <label className="text-sm font-medium text-muted-foreground">Nombre del Restaurante</label>
                  <Input
                    value={restaurantData.name}
                    onChange={(e) => setRestaurantData({ ...restaurantData, name: e.target.value })}
                    readOnly={!canManageRestaurant}
                    disabled={!canManageRestaurant}
                    className={`bg-white/5 border-white/5 h-10 text-sm w-full min-w-0 ${!canManageRestaurant ? "cursor-not-allowed opacity-70" : ""}`}
                    placeholder="Ej. Mi Restaurante Gourmet"
                  />
                </div>
                <div className="space-y-2 min-w-0">
                  <label className="text-sm font-medium text-muted-foreground">CIF / NIF</label>
                  <Input
                    value={restaurantData.tax_id}
                    onChange={(e) => setRestaurantData({ ...restaurantData, tax_id: e.target.value })}
                    readOnly={!canManageRestaurant}
                    disabled={!canManageRestaurant}
                    className={`bg-white/5 border-white/5 h-10 text-sm w-full min-w-0 ${!canManageRestaurant ? "cursor-not-allowed opacity-70" : ""}`}
                    placeholder="B12345678"
                  />
                </div>
                {!canManageRestaurant && (
                  <p className="text-[11px] text-zinc-400">
                    Solo el propietario puede modificar los datos del establecimiento.
                  </p>
                )}
              </div>

              <Button type="submit" disabled={loading} className="w-full h-11 rounded-xl font-bold">
                {loading ? <Loader2 className="h-4 w-4 animate-spin mr-2" /> : "Guardar Cambios"}
              </Button>
            </form>
          )}

          {activeTab === "security" && (
            <div className="space-y-6 animate-in fade-in slide-in-from-right-2 min-w-0">
              {/* Passkeys / Biometría Card */}
              <div className="p-4 rounded-xl bg-purple-950/20 border border-purple-500/20 space-y-3 min-w-0">
                <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2 sm:gap-3 min-w-0">
                  <div className="flex items-start sm:items-center gap-2 min-w-0">
                    <Fingerprint className="w-5 h-5 text-purple-400 shrink-0 mt-0.5 sm:mt-0" />
                    <div className="min-w-0">
                      <h4 className="text-sm font-semibold text-white">Dispositivos & Passkeys</h4>
                      <p className="text-xs text-zinc-400">
                        Inicia sesión con tu huella, FaceID o PIN de este dispositivo.
                      </p>
                    </div>
                  </div>
                  <span className="self-start shrink-0 text-[10px] bg-purple-500/20 text-purple-300 font-bold px-2 py-0.5 rounded-full border border-purple-500/30">
                    Recomendado
                  </span>
                </div>

                <Button
                  type="button"
                  onClick={handleRegisterPasskey}
                  disabled={passkeyLoading}
                  className="w-full bg-purple-600 hover:bg-purple-500 text-white font-medium text-xs min-h-9 h-auto py-2 px-3 rounded-lg flex items-center justify-center gap-2 transition-all shadow-md shadow-purple-900/40"
                >
                  {passkeyLoading ? (
                    <>
                      <Loader2 className="w-4 h-4 animate-spin shrink-0" />
                      <span>Verificando sensor biométrico...</span>
                    </>
                  ) : (
                    <>
                      <ShieldCheck className="w-4 h-4 shrink-0" />
                      <span>Vincular este dispositivo (Passkey)</span>
                    </>
                  )}
                </Button>

                {credentials.length > 0 && (
                  <div className="mt-3 pt-3 border-t border-purple-500/10 space-y-2 min-w-0">
                    <p className="text-[11px] font-semibold text-zinc-400 uppercase tracking-wider">
                      Dispositivos vinculados ({credentials.length})
                    </p>
                    <div className="space-y-1.5 max-h-32 overflow-y-auto pr-1">
                      {credentials.map((cred) => (
                        <div
                          key={cred.id}
                          className="flex items-center justify-between gap-2 p-2 rounded-lg bg-black/40 border border-white/5 text-xs min-w-0"
                        >
                          <div className="flex items-center gap-2 min-w-0">
                            <Fingerprint className="w-3.5 h-3.5 text-zinc-400 shrink-0" />
                            <span className="text-zinc-300 font-mono text-[11px] truncate min-w-0">
                              Passkey #{cred.id} • {new Date(cred.created_at).toLocaleDateString()}
                            </span>
                          </div>
                          <button
                            type="button"
                            onClick={() => handleDeletePasskey(cred.id)}
                            className="text-zinc-500 hover:text-red-400 transition-colors p-1 shrink-0"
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

              {/* Formulario tradicional de cambio de contraseña */}
              <div className="pt-2 border-t border-white/5 min-w-0">
                <h4 className="text-xs font-semibold text-zinc-400 uppercase tracking-wider mb-3">
                  Cambiar Contraseña Tradicional
                </h4>
                <form onSubmit={handleChangePassword} className="space-y-3 min-w-0">
                  <div className="space-y-2 min-w-0">
                    <label className="text-sm font-medium text-muted-foreground">Contraseña Actual</label>
                    <Input
                      type="password"
                      value={passwordData.old_password}
                      onChange={(e) => setPasswordData({ ...passwordData, old_password: e.target.value })}
                      className="bg-white/5 border-white/5 h-10 text-sm w-full min-w-0"
                    />
                  </div>
                  <div className="space-y-2 min-w-0">
                    <label className="text-sm font-medium text-muted-foreground">Nueva Contraseña</label>
                    <Input
                      type="password"
                      value={passwordData.new_password}
                      onChange={(e) => setPasswordData({ ...passwordData, new_password: e.target.value })}
                      className="bg-white/5 border-white/5 h-10 text-sm w-full min-w-0"
                    />
                  </div>
                  <div className="space-y-2 min-w-0">
                    <label className="text-sm font-medium text-muted-foreground">Confirmar Contraseña</label>
                    <Input
                      type="password"
                      value={passwordData.confirm_password}
                      onChange={(e) => setPasswordData({ ...passwordData, confirm_password: e.target.value })}
                      className="bg-white/5 border-white/5 h-10 text-sm w-full min-w-0"
                    />
                  </div>
                  <Button type="submit" disabled={loading} className="w-full bg-zinc-800 hover:bg-zinc-700 text-xs h-10 rounded-xl font-semibold">
                    {loading ? <Loader2 className="h-4 w-4 animate-spin mr-2" /> : "Actualizar Contraseña"}
                  </Button>
                </form>
              </div>
            </div>
          )}

          {activeTab === "payment" && (
            <div className="space-y-6 animate-in fade-in slide-in-from-right-2 flex flex-col justify-center min-h-[300px]">
              
              <div className="flex flex-col items-center text-center space-y-2 mb-4">
                <div className={`inline-flex items-center px-3 py-1 rounded-full border ${planBadgeColor}`}>
                  <span className="text-xs font-bold uppercase tracking-widest">{planBadgeText}</span>
                </div>
                <p className={`text-sm font-medium ${isPro ? 'text-zinc-400' : 'text-zinc-500'}`}>
                  {planSubtitle}
                </p>
              </div>

              <div className="flex flex-col gap-3 max-w-sm mx-auto w-full">
                {flags.billingCheckout ? (
                  <>
                    <Button
                      onClick={() => {
                        handleClose()
                        router.push('/pricing')
                      }}
                      disabled={loading}
                      className="w-full bg-[#00FF66] text-black hover:bg-[#00cc52] font-bold shadow-[0_0_15px_rgba(0,255,102,0.4)] transition-all h-11"
                    >
                      Actualizar Licencia / Ver Planes
                    </Button>

                    <Button
                      variant="outline"
                      onClick={handleManageSubscription}
                      disabled={loading}
                      className="w-full bg-transparent border-white/5 text-zinc-300 hover:text-white hover:bg-white/5 transition-colors h-11"
                    >
                      {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : "Gestionar Facturación y Tarjetas"}
                    </Button>
                  </>
                ) : (
                  <div className="rounded-xl border border-white/10 bg-white/[0.03] p-4 text-center text-xs text-zinc-400">
                    Tu cuenta participa en la Beta Cerrada sin cargos ni tarjeta asociada. La gestión de pagos se habilitará al finalizar el periodo Beta.
                  </div>
                )}
              </div>

            </div>
          )}

          {message.text && (
            <div className={`mt-4 p-3 rounded-lg text-sm text-center font-medium animate-in zoom-in-95 ${
              message.type === "success"
                ? "bg-emerald-500/20 text-emerald-400 border border-emerald-500/30"
                : message.type === "info"
                ? "bg-indigo-500/15 text-indigo-300 border border-indigo-500/30"
                : "bg-red-500/20 text-red-400 border border-red-500/30"
            }`}>
              {message.text}
            </div>
          )}
        </div>
      </div>
    </Dialog>
  )
}
