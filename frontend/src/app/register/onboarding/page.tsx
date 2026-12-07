'use client';

import React, { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useAuthStore } from '@/stores/authStore';
import { authApi } from '@/features/auth/api/authApi';
import { Store, Phone, FileText, Loader2, ArrowRight, ShieldCheck, Sparkles } from 'lucide-react';
import { SimbionteLogo } from '@/components/SimbionteLogo';
import { LegalConsentCheckboxes } from '@/components/legal/LegalConsentCheckboxes';
import { getPostAuthRoute } from '@/lib/authRouting';
import { toast } from 'sonner';

const DNI_RE = /^[0-9]{8}[A-Z]$/;
const NIE_RE = /^[XYZ][0-9]{7}[A-Z]$/;
const CIF_RE = /^[ABCDEFGHJNPQRSUVW][0-9]{7}[0-9A-J]$/;

function normalizeSpanishTaxId(raw: string): string {
  return raw.trim().toUpperCase().replace(/[\s-]+/g, '');
}

function isValidSpanishTaxIdFormat(raw: string): boolean {
  const cleaned = normalizeSpanishTaxId(raw);
  return DNI_RE.test(cleaned) || NIE_RE.test(cleaned) || CIF_RE.test(cleaned);
}

export default function OnboardingPage() {
  const router = useRouter();
  const { user, accessToken, setUser, updateUserPhone } = useAuthStore();

  const [restaurantName, setRestaurantName] = useState(user?.restaurant?.name || '');
  const [phone, setPhone] = useState(user?.phone || '');
  const [taxId, setTaxId] = useState(user?.restaurant?.tax_id || '');
  const [taxIdError, setTaxIdError] = useState<string | null>(null);
  const [acceptBetaTermsAndDpa, setAcceptBetaTermsAndDpa] = useState(
    Boolean(user?.legal_accepted)
  );
  const [acceptAntiHermesDisclaimer, setAcceptAntiHermesDisclaimer] = useState(
    Boolean(user?.legal_accepted)
  );
  const [isSubmitting, setIsSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setTaxIdError(null);

    if (!restaurantName.trim()) {
      toast.error('El nombre del restaurante es obligatorio');
      return;
    }

    if (!phone.trim()) {
      toast.error('El teléfono / WhatsApp es obligatorio para las alertas');
      return;
    }

    const normalizedTaxId = normalizeSpanishTaxId(taxId);
    if (!normalizedTaxId) {
      const msg = 'El CIF/NIF/NIE del establecimiento es obligatorio';
      setTaxIdError(msg);
      toast.error(msg);
      return;
    }

    if (!isValidSpanishTaxIdFormat(normalizedTaxId)) {
      const msg = 'Formato de CIF/NIF/NIE español inválido (ej. B12345674, 12345678Z o X1234567L)';
      setTaxIdError(msg);
      toast.error(msg);
      return;
    }

    if (!accessToken) {
      toast.error('Sesión no encontrada. Por favor, identifícate de nuevo.');
      router.replace('/login');
      return;
    }

    if (!acceptBetaTermsAndDpa || !acceptAntiHermesDisclaimer) {
      toast.error('Debes aceptar los Términos Beta / DPA RGPD y el deslinde Anti-HERMES.');
      return;
    }

    setIsSubmitting(true);
    try {
      const res = await authApi.completeOnboarding({
        restaurant_name: restaurantName.trim(),
        phone: phone.trim(),
        tax_id: normalizedTaxId,
        accept_beta_terms_and_dpa: true,
        accept_anti_hermes_disclaimer: true,
      });

      // Actualizar el estado global de usuario preservando restaurante e id
      type RestaurantSummary = NonNullable<NonNullable<typeof user>['restaurant']>;
      const baseRestaurant = res.user?.restaurant ?? user?.restaurant ?? null;
      const mergedRestaurantRaw =
        res.restaurant || baseRestaurant
          ? {
              ...(baseRestaurant ?? {}),
              ...(res.restaurant ?? {}),
            }
          : null;
      const resolvedRestaurant = mergedRestaurantRaw as RestaurantSummary | null;

      const baseUser = res.user ? { ...(user || {}), ...res.user } : user;
      const nextUser = baseUser
        ? {
            ...baseUser,
            restaurant: resolvedRestaurant,
            restaurant_id:
              resolvedRestaurant?.id ??
              res.user?.restaurant_id ??
              user?.restaurant_id ??
              null,
            phone: res.user?.phone || phone.trim(),
          }
        : null;

      if (nextUser) {
        setUser(nextUser);
        updateUserPhone(nextUser.phone || phone.trim());
      }
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new Event('profileUpdated'));
      }

      toast.success('¡Establecimiento configurado con éxito!');
      router.replace(getPostAuthRoute(nextUser));
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Error al guardar los datos del restaurante';
      if (/cif|nif|nie|fiscal/i.test(msg)) {
        setTaxIdError(msg);
      }
      toast.error(msg);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-black flex flex-col justify-center items-center p-4 relative overflow-hidden">
      {/* Background ambient lighting */}
      <div className="absolute top-0 left-1/2 -translate-x-1/2 w-[800px] h-[400px] bg-purple-900/20 blur-[120px] rounded-full pointer-events-none"></div>

      <div className="z-10 w-full max-w-lg">
        <div className="text-center mb-6 animate-in fade-in slide-in-from-top-4 duration-700 flex flex-col items-center">
          <SimbionteLogo className="w-48 mb-2" />
          <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-emerald-500/10 border border-emerald-500/20 text-emerald-300 text-xs font-semibold mt-2">
            <Sparkles className="w-3.5 h-3.5 text-emerald-400" />
            Paso Final: Configuración de Establecimiento
          </div>
        </div>

        <div className="relative group">
          <div className="absolute -inset-1 bg-gradient-to-r from-purple-600 to-indigo-600 rounded-2xl blur opacity-25 group-hover:opacity-40 transition duration-1000"></div>

          <div className="relative bg-zinc-950 border border-white/5 rounded-2xl p-6 md:p-8 shadow-2xl">
            <div className="mb-6">
              <h2 className="text-xl md:text-2xl font-bold text-white tracking-tight">
                Bienvenido{user?.first_name ? `, ${user.first_name}` : ''}
              </h2>
              <p className="text-zinc-400 mt-1 text-xs md:text-sm">
                Tu cuenta de Google{' '}
                {user?.email && (
                  <span className="text-purple-300 font-medium font-mono">({user.email})</span>
                )}{' '}
                ha sido vinculada. Completa los datos de tu negocio para activar el CFO con IA.
              </p>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4">
              {/* Nombre del Restaurante */}
              <div className="space-y-1 relative">
                <label className="text-[10px] md:text-xs font-semibold text-zinc-400 uppercase tracking-wider ml-1">
                  Nombre del Restaurante / Bar <span className="text-purple-400">*</span>
                </label>
                <div className="relative flex items-center">
                  <Store className="absolute left-3 w-4 h-4 text-zinc-500" />
                  <input
                    type="text"
                    value={restaurantName}
                    onChange={(e) => setRestaurantName(e.target.value)}
                    disabled={isSubmitting}
                    required
                    maxLength={255}
                    className="w-full bg-black/50 border border-white/10 focus:border-purple-500/50 rounded-xl py-2.5 pl-10 pr-4 text-white placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-purple-500/50 text-sm"
                    placeholder="Ej. Restaurante Arzábal"
                  />
                </div>
              </div>

              {/* Teléfono / WhatsApp */}
              <div className="space-y-1 relative">
                <label className="text-[10px] md:text-xs font-semibold text-zinc-400 uppercase tracking-wider ml-1">
                  Teléfono / WhatsApp <span className="text-purple-400">*</span>
                </label>
                <div className="relative flex items-center">
                  <Phone className="absolute left-3 w-4 h-4 text-emerald-500" />
                  <input
                    type="tel"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    disabled={isSubmitting}
                    required
                    maxLength={30}
                    className="w-full bg-black/50 border border-white/10 focus:border-purple-500/50 rounded-xl py-2.5 pl-10 pr-4 text-white placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-purple-500/50 text-sm"
                    placeholder="Ej. +34 612 345 678"
                  />
                </div>
                <p className="text-[10px] text-zinc-500 ml-1">
                  Requerido para alertas automáticas de márgenes y órdenes agénticas por WhatsApp.
                </p>
              </div>

              {/* CIF / NIF / NIE (Obligatorio) */}
              <div className="space-y-1 relative">
                <label className="text-[10px] md:text-xs font-semibold text-zinc-400 uppercase tracking-wider ml-1">
                  CIF / NIF / NIE <span className="text-purple-400">*</span>
                </label>
                <div className="relative flex items-center">
                  <FileText className="absolute left-3 w-4 h-4 text-zinc-500" />
                  <input
                    type="text"
                    value={taxId}
                    onChange={(e) => {
                      setTaxId(e.target.value);
                      if (taxIdError) setTaxIdError(null);
                    }}
                    disabled={isSubmitting}
                    required
                    maxLength={50}
                    className={`w-full bg-black/50 border ${
                      taxIdError
                        ? 'border-red-500/60 focus:border-red-500'
                        : 'border-white/10 focus:border-purple-500/50'
                    } rounded-xl py-2.5 pl-10 pr-4 text-white placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-purple-500/50 text-sm uppercase`}
                    placeholder="B12345674"
                  />
                </div>
                {taxIdError ? (
                  <p className="text-[11px] text-red-400 ml-1">{taxIdError}</p>
                ) : (
                  <p className="text-[10px] text-zinc-500 ml-1">
                    Requerido para vincular tu licencia B2B (1 Local = 1 CIF) y escudo Anti-HERMES.
                  </p>
                )}
              </div>

              <LegalConsentCheckboxes
                compact
                acceptBetaTermsAndDpa={acceptBetaTermsAndDpa}
                acceptAntiHermesDisclaimer={acceptAntiHermesDisclaimer}
                onChangeBetaTermsAndDpa={setAcceptBetaTermsAndDpa}
                onChangeAntiHermesDisclaimer={setAcceptAntiHermesDisclaimer}
                disabled={isSubmitting}
              />

              {/* Botón de Enviar */}
              <button
                type="submit"
                disabled={isSubmitting || !acceptBetaTermsAndDpa || !acceptAntiHermesDisclaimer}
                className="w-full mt-6 bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 text-white font-semibold py-3 px-4 rounded-xl transition-all duration-200 flex items-center justify-center gap-2 border border-purple-400/30 shadow-lg shadow-purple-900/30 disabled:opacity-50 cursor-pointer"
              >
                {isSubmitting ? (
                  <>
                    <Loader2 className="w-5 h-5 animate-spin" />
                    <span>Configurando tu entorno...</span>
                  </>
                ) : (
                  <>
                    <ShieldCheck className="w-5 h-5 text-purple-200" />
                    <span>Activar mi cuenta y entrar</span>
                    <ArrowRight className="w-4 h-4 ml-1" />
                  </>
                )}
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
}
