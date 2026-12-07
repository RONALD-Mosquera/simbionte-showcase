'use client';

import { CostMetric } from '../types';
import { Card } from '@/components/ui/card';
import { cn } from '@/lib/utils';
import { TrendingDown, TrendingUp } from 'lucide-react';

interface FoodCostGaugeProps {
  metric: CostMetric;
}

export function FoodCostGauge({ metric }: FoodCostGaugeProps) {
  const percentage = metric.value;
  const isGood = percentage <= metric.target;
  const isWarning = percentage > metric.target && percentage <= metric.target + 2;
  const colorClass = isGood ? 'text-emerald-500' : isWarning ? 'text-yellow-500' : 'text-red-500';

  return (
    <Card className="p-6 relative overflow-hidden flex flex-col items-center justify-center min-h-[200px]">
      <h3 className="text-lg font-medium text-foreground/80 mb-4">{metric.label}</h3>
      
      {/* SVG Semi-circle Gauge */}
      <div className="relative w-48 h-24 mb-4">
        <svg viewBox="0 0 100 55" className="w-full h-full overflow-visible drop-shadow-sm">
          <path 
            d="M 10 50 A 40 40 0 0 1 90 50" 
            fill="none" 
            className="stroke-muted/30" 
            strokeWidth="10" 
            strokeLinecap="round" 
          />
          <path 
             d="M 10 50 A 40 40 0 0 1 90 50" 
             fill="none" 
             className={cn("transition-all duration-1000 ease-out stroke-current", colorClass)} 
             strokeWidth="10" 
             strokeLinecap="round" 
             strokeDasharray="125.664" 
             strokeDashoffset={125.664 * (1 - Math.min(percentage, 100) / 100)} 
          />
        </svg>
      </div>

      {/* Value Display */}
      <div className="-mt-8 flex flex-col items-center relative z-10">
            <span className={cn("text-4xl font-bold tracking-tighter", colorClass)}>
              {metric.value}%
            </span>
      </div>

      <div className="flex items-center gap-2 mt-4 text-sm text-muted-foreground">
        <span>Objetivo: {metric.target}%</span>
        <span className={cn("flex items-center text-xs px-2 py-0.5 rounded-full bg-muted", 
             metric.trend > 0 ? "text-red-400" : "text-emerald-400"
        )}>
             {metric.trend > 0 ? '+' : ''}{metric.trend}% 
             {metric.trend > 0 ? <TrendingUp size={12} className="ml-1"/> : <TrendingDown size={12} className="ml-1"/>}
        </span>
      </div>
    </Card>
  );
}
