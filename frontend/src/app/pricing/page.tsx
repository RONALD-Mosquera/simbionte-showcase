"use client";

import React, { Suspense, useState, useEffect, useSyncExternalStore } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { Check, Lock, Loader2, Building2, Clock } from 'lucide-react';
import { useAuthStore } from '@/stores/authStore';
import { api, BillingApiError, type CheckoutCycle } from '@/services/apiGateway';
import { SimbionteLogo } from '@/components/SimbionteLogo';
import { resolveFeatureFlags, isBetaFounderUser, computeBetaRemainingDays } from '@/lib/featureFlags';
import { toast } from 'sonner';

const SALES_REP_STORAGE_KEY = 'simbionte_sales_rep_code';
const SALES_REP_EVENT = 'simbionte:sales-rep-updated';
const SALES_REP_CODE_RE = /^[A-Za-z0-9_-]{1,64}$/;

function subscribeSalesRep(callback: () => void): () => void {
  if (typeof window === 'undefined') return () => {};
  window.addEventListener(SALES_REP_EVENT, callback);
  window.addEventListener('storage', callback);
  return () => {
    window.removeEventListener(SALES_REP_EVENT, callback);
    window.removeEventListener('storage', callback);
  };
}

function readSessionRepCode(): string | null {
  if (typeof window === 'undefined') return null;
  try {
    const params = new URLSearchParams(window.location.search);
    const fromUrl = params.get('rep')?.trim() || '';
    if (SALES_REP_CODE_RE.test(fromUrl)) {
      return fromUrl;
    }
    const stored = window.sessionStorage.getItem(SALES_REP_STORAGE_KEY)?.trim() || '';
    if (SALES_REP_CODE_RE.test(stored)) {
      return stored;
    }
  } catch {
    // Ignorar errores de acceso a sessionStorage
  }
  return null;
}

function resolveInitialCycle(rawCycle: string | null): CheckoutCycle {
  const normalized = rawCycle?.trim().toLowerCase();
  if (normalized === 'monthly' || normalized === 'semiannual' || normalized === 'annual') {
    return normalized;
  }
  return 'annual';
}

function PricingContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const cycleParam = searchParams.get('cycle');
  const upgradeParam = searchParams.get('upgrade');
  const [billingCycle, setBillingCycle] = useState<CheckoutCycle>(() => resolveInitialCycle(cycleParam));
  const storedRepCode = useSyncExternalStore(subscribeSalesRep, readSessionRepCode, () => null);
  const urlRepParam = searchParams.get('rep')?.trim() || '';
  const salesRepCode = (SALES_REP_CODE_RE.test(urlRepParam) ? urlRepParam : null) || storedRepCode;
  const { user, isAuthenticated } = useAuthStore();
  const [loading, setLoading] = useState(false);
  const flags = resolveFeatureFlags(user);
  const isBetaFounder = isBetaFounderUser(user);
  const betaDaysLeft = computeBetaRemainingDays(user?.beta_expires_at);

  const isImmediateUpgrade = upgradeParam === '1' || user?.subscription_status === 'ON_TRIAL';

  useEffect(() => {
    if (cycleParam) {
      setBillingCycle(resolveInitialCycle(cycleParam));
    }
  }, [cycleParam]);

  useEffect(() => {
    try {
      const candidate =
        (SALES_REP_CODE_RE.test(urlRepParam) ? urlRepParam : null) ||
        new URLSearchParams(window.location.search).get('rep')?.trim() ||
        '';
      if (SALES_REP_CODE_RE.test(candidate)) {
        window.sessionStorage.setItem(SALES_REP_STORAGE_KEY, candidate);
        window.dispatchEvent(new Event(SALES_REP_EVENT));
      }
    } catch {
      // Ignorar errores de acceso a sessionStorage
    }

    const win =
      typeof window !== 'undefined'
        ? (window as unknown as {
            LemonSqueezy?: { Setup: () => void; Url: { Open: (url: string) => void } };
          })
        : undefined;
    if (win?.LemonSqueezy) {
      win.LemonSqueezy.Setup();
    }
  }, [urlRepParam]);

  const getPrice = () => {
    switch (billingCycle) {
      case 'monthly':
        return '149';
      case 'semiannual':
        return '129';
      case 'annual':
        return '119';
    }
  };

  const getOperationsPrice = () => {
    switch (billingCycle) {
      case 'monthly':
        return '249';
      case 'semiannual':
        return '219';
      case 'annual':
        return '199';
    }
  };

  const getBillingSummary = () => {
    switch (billingCycle) {
      case 'annual':
        return '1.428 € + IVA al año · Cobro Día 1 (sin periodo de auditoría previa) · Ahorro 20%';
      case 'semiannual':
        return isImmediateUpgrade
          ? '774 € + IVA cada 6 meses (Activación inmediata · 500 docs/mes y exportaciones)'
          : '774 € + IVA cada 6 meses · Incluye Despliegue y Auditoría Inicial de 7 Días (0 € hoy)';
      case 'monthly':
        return isImmediateUpgrade
          ? '149 € + IVA / mes (Activación inmediata · 500 docs/mes y exportaciones)'
          : '149 € + IVA / mes · Incluye Despliegue y Auditoría Inicial de 7 Días (0 € hoy)';
    }
  };

  const handleCheckout = async (e: React.MouseEvent) => {
    e.preventDefault();
    if (loading) return;

    if (!isAuthenticated || !user) {
      router.push('/login?redirect=/pricing');
      return;
    }

    const activeRepCode = salesRepCode || readSessionRepCode();
    setLoading(true);
    try {
      const session = await api.createCheckoutSession({
        cycle: billingCycle,
        ...(isImmediateUpgrade ? { skip_trial: true } : {}),
        ...(activeRepCode && SALES_REP_CODE_RE.test(activeRepCode)
          ? { sales_rep_code: activeRepCode }
          : {}),
      });

      const win =
        typeof window !== 'undefined'
          ? (window as unknown as {
              LemonSqueezy?: { Setup: () => void; Url: { Open: (url: string) => void } };
            })
          : undefined;
      if (win?.LemonSqueezy?.Url?.Open) {
        win.LemonSqueezy.Url.Open(session.checkout_url);
      } else {
        window.open(session.checkout_url, '_blank', 'noopener,noreferrer');
      }
    } catch (error: unknown) {
      if (error instanceof BillingApiError) {
        if (error.status === 401 || error.code === 'unauthorized') {
          router.push('/login?redirect=/pricing');
          return;
        }
        if (error.code === 'onboarding_incomplete') {
          toast.warning('Completa tus datos fiscales y WhatsApp', {
            description: error.message,
          });
          router.push('/register/onboarding');
          return;
        }
        toast.error('No se pudo iniciar la suscripción', {
          description: error.message,
        });
        return;
      }
      toast.error('No se pudo iniciar la suscripción', {
        description:
          error instanceof Error ? error.message : 'Inténtalo de nuevo en unos segundos.',
      });
    } finally {
      setLoading(false);
    }
  };

  if (!flags.billingCheckout) {
    return (
      <div className="w-full min-h-screen bg-[#09090B] text-[#FAFAFA] flex flex-col items-center justify-center py-12 px-4">
        <div className="max-w-lg w-full rounded-2xl border border-[#00FF66]/30 bg-zinc-950/90 p-8 text-center space-y-5">
          <div className="flex justify-center">
            <SimbionteLogo className="w-40" />
          </div>
          <div className="inline-flex items-center gap-2 px-3 py-1 bg-[#00FF66]/10 border border-[#00FF66]/20 rounded-full">
            <span className="text-[#00FF66] text-[10px] uppercase font-bold tracking-widest">
              {isBetaFounder ? 'Programa Beta Fundadores' : 'Beta Cerrada Activa'}
            </span>
          </div>
          <h1 className="text-2xl font-black text-white">
            {isBetaFounder ? 'Tu acceso Beta Fundadores está activo' : 'Pagos Online en Preparación'}
          </h1>
          <p className="text-xs text-zinc-400 leading-relaxed">
            {isBetaFounder
              ? `Disfrutas de 60 días gratuitos sin tarjeta de crédito${betaDaysLeft !== null ? ` (${betaDaysLeft} días restantes)` : ''}. El checkout de pago se habilitará automáticamente antes de la finalización de la Beta.`
              : 'La contratación automática mediante pasarela de pago se habilitará al finalizar la Beta Cerrada.'}
          </p>
          <button
            type="button"
            onClick={() => router.replace('/')}
            className="w-full py-3 px-4 rounded-xl bg-[#00FF66] hover:bg-[#00d957] text-black text-xs font-bold uppercase tracking-wider transition-colors"
          >
            Volver al Dashboard
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="w-full min-h-screen bg-[#09090B] text-[#FAFAFA] flex flex-col items-center py-4 sm:py-8 md:py-12 px-3 sm:px-4 relative z-0 overflow-x-hidden">
      <div className="max-w-5xl w-full space-y-8">
        <div className="text-center mb-4 sm:mb-8 animate-in fade-in slide-in-from-bottom-4 duration-700">
          <div className="flex justify-center mb-4 sm:mb-8">
            <SimbionteLogo className="w-36 sm:w-48 md:w-56" />
          </div>
          <div className="inline-flex items-center gap-2 px-3 py-1 bg-[#00FF66]/10 border border-[#00FF66]/20 rounded-full mb-4 sm:mb-6">
            <Lock size={14} className="text-[#00FF66]" />
            <span className="text-[#00FF66] text-[10px] uppercase font-bold tracking-widest">
              Licencia B2B — 1 Local (1 CIF)
            </span>
          </div>
          <h1 className="text-2xl sm:text-3xl md:text-5xl font-black text-white uppercase tracking-tight mb-4">
            Plan <span className="text-transparent bg-clip-text bg-gradient-to-r from-[#00FF66] to-[#008837]">CFO PRO</span>
          </h1>
          <p className="text-slate-400 font-mono text-xs sm:text-sm max-w-xl mx-auto px-2">
            Precios netos B2B (+ IVA). Control financiero, Open Banking PSD2 y auditoría OCR para{' '}
            <strong className="text-white">1 CIF (1 Local)</strong> y hasta{' '}
            <strong className="text-white">500 documentos OCR/mes</strong>.
          </p>
        </div>

        {/* Selector de periodo */}
        <div className="flex justify-center">
          <div className="grid grid-cols-3 sm:inline-flex w-full sm:w-auto max-w-md items-stretch sm:items-center gap-1 p-1 bg-zinc-900/70 border border-white/10 rounded-lg overflow-hidden">
            <button
              type="button"
              onClick={() => setBillingCycle('monthly')}
              className={`px-2 sm:px-6 py-2.5 sm:py-2 text-[11px] sm:text-xs flex items-center justify-center min-w-0 font-bold uppercase transition-all rounded-md border border-transparent ${
                billingCycle === 'monthly'
                  ? 'bg-[#00FF66] text-black shadow-neon-green'
                  : 'text-zinc-400 hover:border-[#7C3AED] hover:text-[#7C3AED] hover:bg-[#7C3AED]/10'
              }`}
            >
              Mensual
            </button>
            <button
              type="button"
              onClick={() => setBillingCycle('semiannual')}
              className={`px-2 sm:px-6 py-2.5 sm:py-2 text-[11px] sm:text-xs flex items-center justify-center min-w-0 font-bold uppercase transition-all rounded-md border border-transparent ${
                billingCycle === 'semiannual'
                  ? 'bg-[#00FF66] text-black shadow-neon-green'
                  : 'text-zinc-400 hover:border-[#7C3AED] hover:text-[#7C3AED] hover:bg-[#7C3AED]/10'
              }`}
            >
              6 Meses
            </button>
            <button
              type="button"
              onClick={() => setBillingCycle('annual')}
              className={`px-2 sm:px-6 py-2 sm:py-2 text-[11px] sm:text-xs font-bold uppercase transition-all rounded-md flex flex-col sm:flex-row items-center justify-center gap-0.5 sm:gap-2 min-w-0 border border-transparent ${
                billingCycle === 'annual'
                  ? 'bg-[#00FF66] text-black shadow-neon-green'
                  : 'text-zinc-400 hover:border-[#7C3AED] hover:text-[#7C3AED] hover:bg-[#7C3AED]/10'
              }`}
            >
              Anual
              <span
                className={`whitespace-nowrap text-[8px] sm:text-[9px] px-1.5 py-0.5 rounded-full leading-tight ${
                  billingCycle === 'annual'
                    ? 'bg-black/20 text-black'
                    : 'bg-[#00FF66]/20 text-[#00FF66]'
                }`}
              >
                Ahorro 20%
              </span>
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 items-stretch">
          {/* Plan Activo: CFO PRO */}
          <div className="lg:col-span-2 bg-white/5 backdrop-blur-md border border-[#00FF66]/30 rounded-3xl overflow-hidden shadow-2xl relative flex flex-col justify-between">
            <div className="absolute top-0 right-0 w-64 h-64 bg-[#00FF66]/5 blur-[100px] pointer-events-none"></div>

            <div className="p-6 sm:p-8 border-b border-white/10 text-center relative z-10">
              <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[#00FF66]/10 border border-[#00FF66]/30 text-[#00FF66] text-[10px] font-bold uppercase tracking-widest mb-4">
                Plan Oficial Activo · CFO PRO
              </div>
              <div className="flex justify-center items-baseline gap-2 mb-2">
                <span className="text-5xl sm:text-6xl font-black text-white">{getPrice()} €</span>
                <span className="text-slate-400 font-mono text-sm">/ mes + IVA</span>
              </div>
              <p className="text-[#00FF66] text-xs sm:text-sm font-mono">
                {getBillingSummary()}
              </p>
              <p className="mt-2 text-[11px] font-mono text-zinc-400 max-w-md mx-auto">
                {billingCycle === 'annual'
                  ? 'El ciclo Anual aplica cobro desde Día 1 para garantizar el 20% de descuento y desbloqueo completo inmediato.'
                  : isImmediateUpgrade
                    ? 'Activación directa de tu plan completo: desbloquea 500 docs OCR/mes, 180 días bancarios y exportaciones al instante.'
                    : 'Despliegue y Auditoría Inicial de 7 Días (hasta 30 docs de calibración, sin exportaciones). Al día 7 se activa tu plan completo automáticamente.'}
              </p>
            </div>

            <div className="p-6 sm:p-8 font-mono text-slate-300 text-xs sm:text-sm grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="space-y-4">
                <div className="flex items-start gap-3">
                  <Check className="text-[#00FF66] shrink-0" size={18} />
                  <span>1 CIF (1 Local) y 1 número de WhatsApp operativo</span>
                </div>
                <div className="flex items-start gap-3">
                  <Check className="text-[#00FF66] shrink-0" size={18} />
                  <span>Hasta 500 documentos OCR/mes (facturas y albaranes)</span>
                </div>
                <div className="flex items-start gap-3">
                  <Check className="text-[#00FF66] shrink-0" size={18} />
                  <span>CFO Virtual 24/7 con Nudges prescriptivos</span>
                </div>
              </div>
              <div className="space-y-4">
                <div className="flex items-start gap-3">
                  <Check className="text-[#00FF66] shrink-0" size={18} />
                  <span>Open Banking PSD2 (Plaid)</span>
                </div>
                <div className="flex items-start gap-3">
                  <Check className="text-[#00FF66] shrink-0" size={18} />
                  <span>Escudo preventivo Anti-HERMES y conciliación bancaria</span>
                </div>
                <div className="flex items-start gap-3">
                  <Check className="text-[#00FF66] shrink-0" size={18} />
                  <span>Garantía de Activación B2B de 14 días bajo uso justo</span>
                </div>
              </div>
            </div>

            <div className="px-6 sm:px-8 pb-6 sm:pb-8 flex flex-col items-center relative z-10 w-full max-w-lg mx-auto">
              <button
                type="button"
                onClick={handleCheckout}
                disabled={loading}
                className="lemonsqueezy-button w-full bg-[#00FF66] text-black font-black uppercase rounded-xl px-4 py-3.5 sm:py-4 text-xs sm:text-sm md:text-base hover:bg-[#00cc52] shadow-neon-green active:scale-[0.98] transition-all flex justify-center items-center gap-2 group disabled:opacity-50 disabled:cursor-wait"
              >
                {loading ? <Loader2 className="w-5 h-5 animate-spin" /> : 'Activar Licencia CFO PRO'}
                {!loading && <Lock size={18} className="group-hover:rotate-12 transition-transform" />}
              </button>

              <p className="mt-4 text-[10px] text-zinc-500 font-mono text-center leading-relaxed">
                Cobro procesado con máxima seguridad B2B por Lemon Squeezy LLC (Merchant of Record).
                Simbionte no almacena los datos de tu tarjeta.
              </p>
              <div className="mt-3 flex flex-wrap items-center justify-center gap-x-4 gap-y-1 text-[10px] font-mono text-zinc-500">
                <a
                  href="https://www.simbionte.net/terminos/"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="hover:text-[#00FF66] underline underline-offset-2 transition-colors"
                >
                  Términos y Condiciones
                </a>
                <a
                  href="https://www.simbionte.net/privacidad/"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="hover:text-[#00FF66] underline underline-offset-2 transition-colors"
                >
                  Política de Privacidad
                </a>
                <a
                  href="https://www.simbionte.net/reembolsos/"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="hover:text-[#00FF66] underline underline-offset-2 transition-colors"
                >
                  Reembolso y Cancelación
                </a>
              </div>
            </div>
          </div>

          {/* Ancla Visual Deshabilitada: OPERACIONES / GRUPOS */}
          <div className="bg-zinc-950/80 border border-[#7C3AED]/25 rounded-3xl p-6 sm:p-7 flex flex-col justify-between relative overflow-hidden opacity-85">
            <div className="space-y-5">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[#7C3AED]/15 border border-[#7C3AED]/30 text-[#7C3AED] text-[10px] font-bold uppercase tracking-widest">
                  <Clock size={12} /> Próximamente
                </span>
                <Building2 size={18} className="text-zinc-500" />
              </div>

              <div>
                <h2 className="text-lg font-black uppercase tracking-tight text-white">
                  OPERACIONES / GRUPOS
                </h2>
                <p className="text-xs font-mono text-zinc-400 mt-1">
                  Lista de espera (&gt;2 locales)
                </p>
              </div>

              <div className="pt-2 border-t border-white/5">
                <div className="flex items-baseline gap-1.5">
                  <span className="text-3xl sm:text-4xl font-black text-zinc-200">
                    {getOperationsPrice()} €
                  </span>
                  <span className="text-xs font-mono text-zinc-400">/ mes + IVA</span>
                </div>
                <p className="text-[11px] font-mono text-zinc-500 mt-1">
                  249 € mensual · 219 € semestral · 199 € anual (+ IVA)
                </p>
              </div>

              <ul className="space-y-2.5 font-mono text-xs text-zinc-400 pt-2">
                <li className="flex items-start gap-2.5">
                  <Check size={15} className="text-[#7C3AED] shrink-0 mt-0.5" />
                  <span>Consolidación multi-sucursal (&gt;2 locales / múltiples CIF)</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check size={15} className="text-[#7C3AED] shrink-0 mt-0.5" />
                  <span>Escandallos técnicos avanzados por plato en Fase 2</span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Check size={15} className="text-[#7C3AED] shrink-0 mt-0.5" />
                  <span>Cuadro comparativo entre locales</span>
                </li>
              </ul>
            </div>

            <div className="pt-6">
              <button
                type="button"
                disabled
                aria-disabled="true"
                className="w-full py-3 px-4 rounded-xl bg-white/5 border border-white/10 text-zinc-400 font-mono text-xs font-bold uppercase tracking-wider cursor-not-allowed"
              >
                Próximamente — Lista de espera (&gt;2 locales)
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export default function PricingPage() {
  return (
    <Suspense
      fallback={
        <div className="w-full min-h-screen bg-[#09090B] flex items-center justify-center">
          <Loader2 className="w-8 h-8 animate-spin text-[#00FF66]" />
        </div>
      }
    >
      <PricingContent />
    </Suspense>
  );
}
