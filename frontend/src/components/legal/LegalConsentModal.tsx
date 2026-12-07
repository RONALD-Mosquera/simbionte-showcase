'use client';

import React, { useState } from 'react';
import { Loader2, ShieldAlert, ArrowRight } from 'lucide-react';
import { toast } from 'sonner';
import { authApi } from '@/features/auth/api/authApi';
import { useAuthStore } from '@/stores/authStore';
import { LegalConsentCheckboxes } from './LegalConsentCheckboxes';

export function LegalConsentModal() {
  const { user, setUser } = useAuthStore();
  const [acceptBetaTermsAndDpa, setAcceptBetaTermsAndDpa] = useState(false);
  const [acceptAntiHermesDisclaimer, setAcceptAntiHermesDisclaimer] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const canSubmit = acceptBetaTermsAndDpa && acceptAntiHermesDisclaimer && !submitting;

  const handleAccept = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!acceptBetaTermsAndDpa || !acceptAntiHermesDisclaimer) {
      setErrorMsg('Debes marcar ambas casillas para continuar.');
      return;
    }

    setErrorMsg(null);
    setSubmitting(true);
    try {
      const updatedUser = await authApi.acceptLegalTerms({
        accept_beta_terms_and_dpa: true,
        accept_anti_hermes_disclaimer: true,
      });
      setUser({
        ...(user ?? {}),
        ...updatedUser,
        legal_accepted: true,
      });
      toast.success('Consentimiento legal y RGPD registrado');
    } catch (err: unknown) {
      const msg =
        err instanceof Error
          ? err.message
          : 'No se pudo registrar el consentimiento legal. Inténtalo de nuevo.';
      setErrorMsg(msg);
      toast.error(msg);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/90 backdrop-blur-md p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="legal-firewall-title"
    >
      <div className="w-full max-w-xl rounded-2xl border border-purple-500/30 bg-[#0b0b0f] p-6 md:p-8 shadow-2xl space-y-5">
        <div className="space-y-2">
          <div className="inline-flex items-center gap-2 rounded-full border border-amber-500/30 bg-amber-500/10 px-3 py-1 text-[11px] font-mono uppercase tracking-wider text-amber-300">
            <ShieldAlert className="h-3.5 w-3.5" />
            Activación de Acceso Beta Cerrada
          </div>
          <h2 id="legal-firewall-title" className="text-xl md:text-2xl font-bold text-white">
            Confirmación Legal y Encargo RGPD
          </h2>
          <p className="text-xs md:text-sm text-zinc-400 leading-relaxed">
            Antes de subir facturas, consultar métricas o activar las alertas del local, confirma los
            términos del Programa Beta Fundadores (60 días) y el alcance informativo Anti-HERMES.
          </p>
        </div>

        <form onSubmit={(e) => void handleAccept(e)} className="space-y-4">
          <LegalConsentCheckboxes
            acceptBetaTermsAndDpa={acceptBetaTermsAndDpa}
            acceptAntiHermesDisclaimer={acceptAntiHermesDisclaimer}
            onChangeBetaTermsAndDpa={(v) => {
              setAcceptBetaTermsAndDpa(v);
              setErrorMsg(null);
            }}
            onChangeAntiHermesDisclaimer={(v) => {
              setAcceptAntiHermesDisclaimer(v);
              setErrorMsg(null);
            }}
            disabled={submitting}
          />

          {errorMsg && (
            <p className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300">
              {errorMsg}
            </p>
          )}

          <button
            type="submit"
            disabled={!canSubmit}
            className="w-full rounded-xl bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 py-3 px-4 text-sm font-semibold text-white flex items-center justify-center gap-2 border border-purple-400/30 transition-all disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
          >
            {submitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Registrando aceptación...
              </>
            ) : (
              <>
                Confirmar y Acceder a Simbionte
                <ArrowRight className="h-4 w-4" />
              </>
            )}
          </button>
        </form>
      </div>
    </div>
  );
}
