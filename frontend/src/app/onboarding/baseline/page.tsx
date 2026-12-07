'use client';

import React from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { ArrowRight, Landmark, MonitorSpeaker, Sparkles, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { SimbionteLogo } from '@/components/SimbionteLogo';
import { HistoricalBaselineWorkspace } from '@/features/finance/components/baseline/HistoricalBaselineWorkspace';
import { useBaselineStore } from '@/stores/baselineStore';
import { useAuthStore } from '@/stores/authStore';
import { resolveFeatureFlags } from '@/lib/featureFlags';

export default function OnboardingBaselinePage() {
  const router = useRouter();
  const { skipOnboarding, isSaving } = useBaselineStore();
  const user = useAuthStore((state) => state.user);
  const flags = resolveFeatureFlags(user);

  const handleSkip = async () => {
    const status = await skipOnboarding();
    if (status) {
      router.replace('/');
    }
  };

  return (
    <div className="min-h-screen bg-[#0a0a0a] text-white">
      <div className="container mx-auto max-w-6xl px-4 py-6 md:py-8 space-y-6">
        {/* Top Onboarding Header */}
        <header className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-white/10 pb-5">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-xl bg-primary/10 border border-primary/20 flex items-center justify-center shrink-0">
              <SimbionteLogo showText={false} className="w-7 h-7" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-[10px] font-bold uppercase tracking-widest px-2 py-0.5 rounded-full bg-[#00FF66]/15 text-[#00FF66] border border-[#00FF66]/30 inline-flex items-center gap-1">
                  <Sparkles className="w-3 h-3" />
                  Paso Opcional · Día 1
                </span>
              </div>
              <h1 className="text-lg md:text-2xl font-bold tracking-tight text-white mt-0.5">
                Activa tu CFO en 3 minutos (o explora primero)
              </h1>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <Button
              type="button"
              variant="outline"
              onClick={() => void handleSkip()}
              disabled={isSaving}
              className="border-white/15 bg-zinc-900 hover:bg-zinc-800 text-zinc-200 h-10 px-4 rounded-xl text-xs md:text-sm font-semibold"
            >
              {isSaving ? (
                <Loader2 className="w-4 h-4 mr-2 animate-spin" />
              ) : (
                <ArrowRight className="w-4 h-4 mr-2 text-zinc-400" />
              )}
              Omitir por ahora y explorar
            </Button>
          </div>
        </header>

        {/* Fast Switch Shortcuts to Automated Integrations */}
        {(flags.openBanking || flags.posIntegration) && (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {flags.openBanking && (
              <Link
                href="/connect-bank"
                className="rounded-xl border border-white/10 bg-zinc-950/70 hover:bg-zinc-900 hover:border-emerald-500/40 p-3.5 flex items-center justify-between transition-colors group"
              >
                <div className="flex items-center gap-3">
                  <div className="p-2 rounded-lg bg-emerald-500/10 text-emerald-400">
                    <Landmark className="w-4 h-4" />
                  </div>
                  <div>
                    <p className="text-xs font-bold text-white">¿Prefieres conectar tu banco ahora?</p>
                    <p className="text-[11px] text-zinc-400">Open Banking automático y conciliación IA</p>
                  </div>
                </div>
                <ArrowRight className="w-4 h-4 text-zinc-500 group-hover:text-emerald-400 transition-colors" />
              </Link>
            )}

            {flags.posIntegration && (
              <Link
                href="/connect-tpv"
                className="rounded-xl border border-white/10 bg-zinc-950/70 hover:bg-zinc-900 hover:border-violet-500/40 p-3.5 flex items-center justify-between transition-colors group"
              >
                <div className="flex items-center gap-3">
                  <div className="p-2 rounded-lg bg-violet-500/10 text-violet-400">
                    <MonitorSpeaker className="w-4 h-4" />
                  </div>
                  <div>
                    <p className="text-xs font-bold text-white">¿Prefieres vincular tu TPV?</p>
                    <p className="text-[11px] text-zinc-400">Ágora, Redsys, Square, Lightspeed o Poster POS</p>
                  </div>
                </div>
                <ArrowRight className="w-4 h-4 text-zinc-500 group-hover:text-violet-400 transition-colors" />
              </Link>
            )}
          </div>
        )}

        {/* Workspace 3M */}
        <HistoricalBaselineWorkspace isOnboardingMode />
      </div>
    </div>
  );
}
