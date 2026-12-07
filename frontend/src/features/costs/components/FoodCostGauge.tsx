'use client';

import { CostMetric } from '../types';
import { Card } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import { Minus, TrendingDown, TrendingUp } from 'lucide-react';

interface FoodCostGaugeProps {
  metric: CostMetric;
}

export function FoodCostGauge({ metric }: FoodCostGaugeProps) {
  const hasData = metric.hasData !== false;
  const percentage = hasData ? metric.value : 0;
  const r = 80;
  const circ = Math.PI * r;
  const fillPercentage = Math.min(Math.max(percentage / 50, 0), 1); // 50% is the max gauge value
  const offset = circ - fillPercentage * circ;

  const isGood = hasData && percentage <= metric.target;
  const isWarning = hasData && percentage > metric.target && percentage <= metric.target + 2;
  const colorClass = !hasData
    ? 'text-zinc-400'
    : isGood
      ? 'text-emerald-500'
      : isWarning
        ? 'text-yellow-500'
        : 'text-red-500';

  return (
    <Card className="p-6 relative overflow-hidden flex flex-col items-center justify-center min-h-[200px]">
      <h3 className="text-lg font-medium text-foreground/80 mb-4">{metric.label}</h3>

      {/* Semi-circle SVG Gauge */}
      <div className="relative w-48 h-24 mb-4 flex items-end justify-center">
        <svg viewBox="0 0 200 100" className="absolute top-0 left-0 w-full h-full overflow-visible">
          {/* Background Arc */}
          <path
            d="M 20 90 A 80 80 0 0 1 180 90"
            fill="none"
            className="stroke-muted/30"
            strokeWidth="16"
            strokeLinecap="round"
          />

          {/* Active Arc */}
          <path
            d="M 20 90 A 80 80 0 0 1 180 90"
            fill="none"
            className={cn(
              'transition-all duration-1000 ease-out',
              !hasData
                ? 'stroke-zinc-600/40'
                : isGood
                  ? 'stroke-emerald-500'
                  : isWarning
                    ? 'stroke-yellow-500'
                    : 'stroke-red-500'
            )}
            strokeWidth="16"
            strokeLinecap="round"
            strokeDasharray={circ}
            strokeDashoffset={offset}
          />
        </svg>

        {/* Value Display inside the arc */}
        <div className="absolute bottom-0 flex flex-col items-center">
          <span className={cn('text-4xl font-bold tracking-tighter', colorClass)}>
            {hasData ? `${metric.value}%` : '—'}
          </span>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-center gap-2 mt-4 text-sm text-muted-foreground">
        <span>Objetivo: {metric.target}%</span>
        {hasData ? (
          <span
            className={cn(
              'flex items-center text-xs px-2 py-0.5 rounded-full bg-muted',
              metric.trend > 0
                ? 'text-red-400'
                : metric.trend < 0
                  ? 'text-emerald-400'
                  : 'text-zinc-400'
            )}
          >
            {metric.trend > 0 ? '+' : ''}
            {metric.trend}%
            {metric.trend > 0 ? (
              <TrendingUp size={12} className="ml-1" />
            ) : metric.trend < 0 ? (
              <TrendingDown size={12} className="ml-1" />
            ) : (
              <Minus size={12} className="ml-1" />
            )}
          </span>
        ) : (
          <span className="text-xs px-2 py-0.5 rounded-full bg-white/5 text-zinc-400">
            Sin datos aún
          </span>
        )}
      </div>
      {metric.period && (
        <p className="text-[11px] text-zinc-500 mt-1">{metric.period}</p>
      )}
    </Card>
  );
}
