import { Alert } from '../types';
import { AlertTriangle, Info, TrendingDown, TrendingUp } from 'lucide-react';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

interface AlertCardProps {
  alert: Alert;
  onAction?: (id: string, action: 'accept' | 'dismiss') => void;
}

export function AlertCard({ alert, onAction }: AlertCardProps) {
  const isNegative = alert.type === 'risk' || (alert.type === 'warning' && alert.amount < 0);
  const isPositive = alert.type === 'opportunity' || alert.amount > 0;

  const borderColor = isNegative
    ? 'border-red-500/50 hover:border-red-500'
    : isPositive
    ? 'border-emerald-500/50 hover:border-emerald-500'
    : 'border-yellow-500/50 hover:border-yellow-500';

  const bgGradient = isNegative
    ? 'bg-gradient-to-br from-red-500/10 to-transparent'
    : isPositive
    ? 'bg-gradient-to-br from-emerald-500/10 to-transparent'
    : 'bg-gradient-to-br from-yellow-500/10 to-transparent';

  const iconColor = isNegative
    ? 'text-red-500'
    : isPositive
    ? 'text-emerald-500'
    : 'text-yellow-500';

  return (
    <Card className={cn(
      "relative overflow-hidden transition-all duration-300 hover:shadow-lg backdrop-blur-md border",
      borderColor,
      bgGradient
    )}>
      <div className="p-4 flex flex-col md:flex-row gap-4 items-start md:items-center justify-between">
        
        {/* Icon & Content */}
        <div className="flex gap-4 items-start">
          <div className={cn("p-3 rounded-full bg-background/40 backdrop-blur-sm shadow-inner", iconColor)}>
            {isNegative ? <AlertTriangle size={24} /> : isPositive ? <TrendingUp size={24} /> : <Info size={24} />}
          </div>
          
          <div className="space-y-1">
            <h3 className="font-semibold text-lg leading-none tracking-tight flex items-center gap-2">
              {alert.title}
              {alert.priority === 'high' && (
                <span className="text-xs font-bold px-2 py-0.5 rounded-full bg-red-500/20 text-red-500 uppercase tracking-wider">
                  Crítico
                </span>
              )}
            </h3>
            <p className="text-muted-foreground text-sm max-w-md">
              {alert.description}
            </p>
          </div>
        </div>

        {/* Amount & Actions */}
        <div className="flex flex-col items-end gap-3 w-full md:w-auto">
          <div className={cn(
            "text-2xl font-bold font-mono tracking-tight flex items-center gap-1",
            isNegative ? "text-red-400" : isPositive ? "text-emerald-400" : "text-yellow-400"
          )}>
            {alert.amount > 0 ? '+' : ''}{alert.amount} {alert.currency}
            {isNegative ? <TrendingDown size={20} /> : isPositive ? <TrendingUp size={20} /> : null}
          </div>
          
          <div className="flex gap-2 w-full md:w-auto">
            <Button 
              variant="outline" 
              size="sm" 
              className="flex-1 md:flex-none border-white/5 hover:border-white/10 hover:bg-white/5 transition-all duration-300"
              onClick={() => onAction?.(alert.id, 'dismiss')}
            >
              Ignorar
            </Button>
            <Button 
              size="sm"
              className={cn(
                "flex-1 md:flex-none text-white shadow-lg shadow-black/20",
                isNegative ? "bg-red-600 hover:bg-red-700" : isPositive ? "bg-emerald-600 hover:bg-emerald-700" : "bg-yellow-600 hover:bg-yellow-700"
              )}
              onClick={() => onAction?.(alert.id, 'accept')}
            >
              {alert.actionLabel}
            </Button>
          </div>
        </div>
      </div>
    </Card>
  );
}
