'use client';

import React from 'react';
import { ShieldCheck } from 'lucide-react';

interface LegalConsentCheckboxesProps {
  acceptBetaTermsAndDpa: boolean;
  acceptAntiHermesDisclaimer: boolean;
  onChangeBetaTermsAndDpa: (checked: boolean) => void;
  onChangeAntiHermesDisclaimer: (checked: boolean) => void;
  disabled?: boolean;
  betaTermsError?: string;
  antiHermesError?: string;
  compact?: boolean;
}

export function LegalConsentCheckboxes({
  acceptBetaTermsAndDpa,
  acceptAntiHermesDisclaimer,
  onChangeBetaTermsAndDpa,
  onChangeAntiHermesDisclaimer,
  disabled = false,
  betaTermsError,
  antiHermesError,
  compact = false,
}: LegalConsentCheckboxesProps) {
  const paddingClass = compact ? 'p-3' : 'p-3.5';

  return (
    <div className="space-y-3 rounded-xl border border-white/10 bg-white/[0.02] p-3.5">
      <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-purple-300">
        <ShieldCheck className="h-3.5 w-3.5 text-[#00FF66]" />
        Cortafuegos Legal Beta &amp; RGPD
      </div>

      <label
        className={`flex items-start gap-2.5 rounded-lg border border-white/5 bg-black/40 ${paddingClass} text-xs text-zinc-300 cursor-pointer hover:border-purple-500/30 transition-colors`}
      >
        <input
          type="checkbox"
          checked={acceptBetaTermsAndDpa}
          onChange={(e) => onChangeBetaTermsAndDpa(e.target.checked)}
          disabled={disabled}
          className="mt-0.5 h-4 w-4 shrink-0 rounded border-zinc-600 bg-zinc-900 accent-purple-500"
        />
        <span className="leading-relaxed">
          Acepto los{' '}
          <a
            href="https://www.simbionte.net/terminos/"
            target="_blank"
            rel="noopener noreferrer"
            className="text-purple-300 underline underline-offset-2 hover:text-white"
          >
            Términos de la Beta Cerrada Gratuita (60 días, sin SLA comercial, cupo 150 docs/mes)
          </a>{' '}
          y el{' '}
          <a
            href="https://www.simbionte.net/privacidad/"
            target="_blank"
            rel="noopener noreferrer"
            className="text-purple-300 underline underline-offset-2 hover:text-white"
          >
            Acuerdo de Encargo de Tratamiento de Datos (DPA · Art. 28 RGPD)
          </a>
          .
        </span>
      </label>
      {betaTermsError && <p className="text-xs text-red-400">{betaTermsError}</p>}

      <label
        className={`flex items-start gap-2.5 rounded-lg border border-white/5 bg-black/40 ${paddingClass} text-xs text-zinc-300 cursor-pointer hover:border-purple-500/30 transition-colors`}
      >
        <input
          type="checkbox"
          checked={acceptAntiHermesDisclaimer}
          onChange={(e) => onChangeAntiHermesDisclaimer(e.target.checked)}
          disabled={disabled}
          className="mt-0.5 h-4 w-4 shrink-0 rounded border-zinc-600 bg-zinc-900 accent-purple-500"
        />
        <span className="leading-relaxed">
          Comprendo el <strong className="text-white">Deslinde Anti-HERMES / Veri*Factu</strong>:
          Simbionte es una herramienta preventiva de pre-auditoría y control interno de márgenes;{' '}
          <strong className="text-white">NO</strong> es un Sistema Informático de Facturación (SIF)
          emisor Veri*Factu ni sustituye la revisión y presentación oficial de impuestos por mi
          asesoría fiscal o contable.
        </span>
      </label>
      {antiHermesError && <p className="text-xs text-red-400">{antiHermesError}</p>}
    </div>
  );
}
