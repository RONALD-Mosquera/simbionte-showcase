'use client';

import React, { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import {
  Sparkles,
  TrendingDown,
  Target,
  Landmark,
  ArrowRight,
  BellRing,
  CheckCircle2,
  Loader2,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import type { BaselineNudgeGenerated, BaselineSummary } from '@/services/api';
import { formatEur } from '@/features/finance/baseline/baselineUtils';

interface AhaMarginCardProps {
  summary: BaselineSummary;
  nudgesGenerated: BaselineNudgeGenerated[];
  onDismiss: () => void;
}

export function AhaMarginCard({ summary, nudgesGenerated, onDismiss }: AhaMarginCardProps) {
  const router = useRouter();
  const [calibrating, setCalibrating] = useState(true);

  useEffect(() => {
    const timer = window.setTimeout(() => setCalibrating(false), 1200);
    return () => window.clearTimeout(timer);
  }, []);

  if (calibrating) {
    return (
      <div className="rounded-2xl border border-emerald-500/30 bg-zinc-950/90 p-8 flex flex-col items-center justify-center text-center space-y-4 animate-in fade-in duration-300">
        <div className="relative flex items-center justify-center">
          <div className="w-14 h-14 rounded-full border-2 border-emerald-500/20" />
          <Loader2 className="w-8 h-8 text-[#00FF66] animate-spin absolute" />
        </div>
        <div className="space-y-1">
          <h3 className="text-base md:text-lg font-bold text-white">
            Calibrando Motor CFO e Inteligencia Anti-HERMES…
          </h3>
          <p className="text-xs text-zinc-400">
            Calculando Prime Cost real, punto de equilibrio diario y los 4 Nudges Día 1.
          </p>
        </div>
      </div>
    );
  }

  const prime = summary.prime_cost_ratio;
  const primeColor =
    prime <= 60
      ? 'text-[#00FF66]'
      : prime <= 68
        ? 'text-amber-400'
        : 'text-red-400';

  return (
    <div className="rounded-2xl border border-[#00FF66]/35 bg-gradient-to-br from-emerald-950/35 via-zinc-950 to-violet-950/30 p-5 md:p-7 space-y-6 shadow-2xl shadow-emerald-950/20 animate-in fade-in zoom-in-95 duration-300">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-white/10 pb-4">
        <div className="space-y-1">
          <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-[#00FF66]/15 border border-[#00FF66]/30 text-[#00FF66] text-[11px] font-bold uppercase tracking-wider">
            <Sparkles className="w-3.5 h-3.5" />
            Radiografía de Margen Día 1
          </div>
          <h2 className="text-xl md:text-2xl font-bold text-white tracking-tight">
            Modo Ciego Desactivado — Tu CFO ya conoce tu estructura
          </h2>
          <p className="text-xs md:text-sm text-zinc-400">
            Basado en tus últimos {summary.months_count} meses declarados (etiquetados como{' '}
            <span className="font-mono text-zinc-300">SELF_DECLARED_BASELINE</span>).
          </p>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <CheckCircle2 className="w-5 h-5 text-[#00FF66]" />
          <span className="text-xs font-semibold text-emerald-300">
            Dashboard &amp; Nudges Actualizados
          </span>
        </div>
      </div>

      {/* 4 Métricas Aha! */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
        <div className="rounded-xl bg-black/40 border border-white/10 p-4 space-y-1">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
            Prime Cost Real (3M)
          </p>
          <p className={`text-2xl font-extrabold font-mono ${primeColor}`}>
            {prime.toFixed(1)}%
          </p>
          <p className="text-[11px] text-zinc-400">
            Food {summary.food_cost_ratio.toFixed(1)}% + Personal {summary.labor_cost_ratio.toFixed(1)}%
          </p>
        </div>

        <div className="rounded-xl bg-black/40 border border-white/10 p-4 space-y-1">
          <div className="flex items-center justify-between">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
              Fuga vs Benchmark 60%
            </p>
            <TrendingDown className="w-4 h-4 text-amber-400" />
          </div>
          <p className="text-2xl font-extrabold font-mono text-white">
            {formatEur(summary.monthly_leak_vs_60_pct)}
            <span className="text-xs font-normal text-zinc-400">/mes</span>
          </p>
          <p className="text-[11px] text-zinc-400">
            {summary.monthly_leak_vs_60_pct > 0
              ? 'Potencial recuperable optimizando compras y turnos'
              : 'Por debajo del benchmark crítico del 60%'}
          </p>
        </div>

        <div className="rounded-xl bg-black/40 border border-white/10 p-4 space-y-1">
          <div className="flex items-center justify-between">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
              Break-Even Diario
            </p>
            <Target className="w-4 h-4 text-cyan-400" />
          </div>
          <p className="text-2xl font-extrabold font-mono text-cyan-300">
            {formatEur(summary.break_even_daily)}
            <span className="text-xs font-normal text-zinc-400">/día</span>
          </p>
          <p className="text-[11px] text-zinc-400">
            Facturación mínima diaria para cubrir costes
          </p>
        </div>

        <div className="rounded-xl bg-black/40 border border-white/10 p-4 space-y-1">
          <div className="flex items-center justify-between">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
              Hucha AEAT Semanal
            </p>
            <Landmark className="w-4 h-4 text-violet-400" />
          </div>
          <p className="text-2xl font-extrabold font-mono text-violet-300">
            {formatEur(summary.aeat_weekly_reserve)}
            <span className="text-xs font-normal text-zinc-400">/sem</span>
          </p>
          <p className="text-[11px] text-zinc-400">
            Apartado recomendado para llegar tranquilo al día 20
          </p>
        </div>
      </div>

      {/* Nudges generados */}
      {nudgesGenerated.length > 0 && (
        <div className="rounded-xl border border-white/10 bg-black/30 p-4 space-y-2.5">
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-zinc-300">
            <BellRing className="w-4 h-4 text-[#00FF66]" />
            Nudges Día 1 activados en tu Panel ({nudgesGenerated.length})
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
            {nudgesGenerated.map((nudge) => (
              <div
                key={nudge.id}
                className="p-3 rounded-lg bg-zinc-900/70 border border-white/5 space-y-1"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-bold text-white">{nudge.title}</span>
                  <span
                    className={`text-[10px] px-2 py-0.5 rounded-full font-bold uppercase ${
                      nudge.severity === 'CRITICAL'
                        ? 'bg-red-500/20 text-red-300 border border-red-500/30'
                        : nudge.severity === 'HIGH'
                          ? 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                          : 'bg-sky-500/20 text-sky-300 border border-sky-500/30'
                    }`}
                  >
                    {nudge.severity}
                  </span>
                </div>
                <p className="text-[11px] text-zinc-400 line-clamp-2">{nudge.description}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* CTAs */}
      <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3 pt-1">
        <Button
          type="button"
          variant="ghost"
          onClick={onDismiss}
          className="text-zinc-400 hover:text-white"
        >
          Seguir ajustando celdas
        </Button>

        <Button
          type="button"
          onClick={() => router.push('/')}
          className="bg-[#00FF66] text-black hover:bg-[#00d957] font-bold h-11 px-6 rounded-xl shadow-lg shadow-emerald-950/40"
        >
          Ir al Dashboard y ver los 4 Nudges
          <ArrowRight className="w-4 h-4 ml-2" />
        </Button>
      </div>
    </div>
  );
}
