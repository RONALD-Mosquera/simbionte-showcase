"use client"

import React from 'react';
import { Card } from '@/components/ui/card';
import { AlertTriangle, TrendingUp, Zap, ChevronRight, AlertOctagon } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useRouter } from 'next/navigation';
import type { Alert as DashboardAlert } from '@/services/api';

interface ProactiveNudgesProps {
  alerts?: DashboardAlert[];
  dataSource?: 'verified_live' | 'manual_baseline' | 'none';
}

function resolveAlertRoute(type: string): string {
  const upperType = type.toUpperCase();
  if (
    upperType.includes('LABOR') ||
    upperType.includes('EFFICIENCY') ||
    upperType.includes('STAFF') ||
    upperType.includes('WASTE') ||
    upperType.includes('PRIME')
  ) {
    return '/efficiency';
  }
  if (
    upperType.includes('FINANCE') ||
    upperType.includes('CASH') ||
    upperType.includes('BANK') ||
    upperType.includes('TAX') ||
    upperType.includes('AEAT') ||
    upperType.includes('PRICE') ||
    upperType.includes('FOOD') ||
    upperType.includes('COGS')
  ) {
    return '/finance';
  }
  return '/alerts';
}

function getSeverityStyles(severity: string) {
  const upper = severity.toUpperCase();
  if (upper === 'CRITICAL') {
    return {
      icon: <AlertOctagon className="w-5 h-5 text-red-500 drop-shadow-[0_0_8px_rgba(239,68,68,0.5)]" />,
      badge: 'Prioridad Crítica',
      color: 'border-red-500/40 bg-red-950/20',
      badgeColor: 'text-red-400 border-red-500/20 bg-red-500/10',
      hoverColor: 'group-hover:border-red-500/50',
      actionText: 'Revisar alerta crítica',
    };
  }
  if (upper === 'HIGH') {
    return {
      icon: <AlertTriangle className="w-5 h-5 text-orange-400 drop-shadow-[0_0_8px_rgba(249,115,22,0.5)]" />,
      badge: 'Prioridad Alta',
      color: 'border-orange-500/40 bg-orange-950/20',
      badgeColor: 'text-orange-400 border-orange-500/20 bg-orange-500/10',
      hoverColor: 'group-hover:border-orange-500/50',
      actionText: 'Ver plan de acción',
    };
  }
  if (upper === 'OPPORTUNITY') {
    return {
      icon: <TrendingUp className="w-5 h-5 text-emerald-400 drop-shadow-[0_0_8px_rgba(52,211,153,0.5)]" />,
      badge: 'Oportunidad CFO',
      color: 'border-emerald-500/30 bg-emerald-950/20',
      badgeColor: 'text-emerald-400 border-emerald-500/20 bg-emerald-500/10',
      hoverColor: 'group-hover:border-emerald-500/50',
      actionText: 'Explorar oportunidad',
    };
  }
  return {
    icon: <Zap className="w-5 h-5 text-indigo-400 drop-shadow-[0_0_8px_rgba(129,140,248,0.5)]" />,
    badge: upper === 'MEDIUM' ? 'Prioridad Media' : 'Sugerencia CFO',
    color: 'border-indigo-500/30 bg-indigo-950/20',
    badgeColor: 'text-indigo-400 border-indigo-500/20 bg-indigo-500/10',
    hoverColor: 'group-hover:border-indigo-500/50',
    actionText: 'Ver detalle',
  };
}

export function ProactiveNudges({ alerts = [], dataSource }: ProactiveNudgesProps) {
  const router = useRouter();

  const criticalAlerts = alerts.filter((alert) => {
    const sev = alert.severity.toUpperCase();
    return sev === 'CRITICAL' || sev === 'HIGH';
  });

  const cfoSuggestions = alerts.filter((alert) => {
    const sev = alert.severity.toUpperCase();
    return sev !== 'CRITICAL' && sev !== 'HIGH';
  });

  if (dataSource === 'none' || (criticalAlerts.length === 0 && cfoSuggestions.length === 0)) {
    return null;
  }

  const renderAlertCard = (alert: DashboardAlert) => {
    const styles = getSeverityStyles(alert.severity);
    const targetRoute = resolveAlertRoute(alert.type);

    return (
      <Card
        key={alert.id}
        onClick={() => router.push(targetRoute)}
        className={cn(
          "p-4 md:p-5 rounded-2xl border transition-all hover:scale-[1.01] cursor-pointer flex flex-col justify-between h-full relative overflow-hidden group",
          styles.color
        )}
      >
        <div className="absolute inset-0 bg-gradient-to-br from-white/5 to-transparent opacity-0 group-hover:opacity-100 transition-opacity" />
        <div>
          <div className="flex items-start justify-between mb-3">
            <div className="p-2 rounded-xl bg-black/50 border border-white/5">
              {styles.icon}
            </div>
            <div className={cn("px-2 py-1 rounded-full border text-[10px] font-bold uppercase tracking-wider", styles.badgeColor)}>
              {styles.badge}
            </div>
          </div>
          <h4 className="font-bold text-white mb-1">{alert.title}</h4>
          <p className="text-sm text-zinc-400 leading-relaxed mb-4">
            {alert.description}
          </p>
        </div>
        <div
          className={cn("flex items-center justify-between w-full p-3 rounded-xl bg-black/40 hover:bg-black/80 border border-white/5 text-sm font-medium text-white transition-colors", styles.hoverColor)}
        >
          <span>{styles.actionText}</span>
          <ChevronRight className="w-4 h-4 text-zinc-500 group-hover:text-white transition-colors" />
        </div>
      </Card>
    );
  };

  return (
    <div className="space-y-4 md:space-y-8">
      {criticalAlerts.length > 0 && (
        <div className="space-y-4">
          <h3 className="text-sm font-black text-red-500 flex items-center gap-2 uppercase tracking-widest">
            <AlertOctagon className="w-4 h-4" />
            Alertas Críticas
          </h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 md:gap-4">
            {criticalAlerts.map(renderAlertCard)}
          </div>
        </div>
      )}

      {cfoSuggestions.length > 0 && (
        <div className="space-y-4">
          <h3 className="text-sm font-black text-emerald-400 flex items-center gap-2 uppercase tracking-widest">
            <SparklesIcon className="w-4 h-4" />
            Sugerencias del CFO AI
          </h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 md:gap-4">
            {cfoSuggestions.map(renderAlertCard)}
          </div>
        </div>
      )}
    </div>
  );
}

function SparklesIcon(props: React.SVGProps<SVGSVGElement>) {
  return (
    <svg
      {...props}
      xmlns="http://www.w3.org/2000/svg"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z" />
    </svg>
  );
}
