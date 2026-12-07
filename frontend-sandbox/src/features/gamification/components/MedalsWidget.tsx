import { Badge } from '../types';
import { cn } from '@/lib/utils';

interface MedalsWidgetProps {
  badges: Badge[];
}

export function MedalsWidget({ badges }: MedalsWidgetProps) {
  return (
    <div className="space-y-4">
      <h3 className="text-lg font-semibold text-foreground/80">Medallas</h3>
      <div className="grid grid-cols-2 gap-3">
        {badges.map((badge) => (
          <div 
            key={badge.id} 
            className={cn(
              "flex flex-col items-center justify-center p-3 rounded-xl border transition-all",
              badge.unlocked 
                ? "bg-primary/5 border-primary/20" 
                : "bg-muted/5 border-white/5 opacity-50 grayscale"
            )}
          >
            <div className="text-3xl mb-2">{badge.icon}</div>
            <div className="text-center">
              <p className="font-semibold text-xs mb-1">{badge.name}</p>
              <p className="text-[10px] text-muted-foreground leading-tight line-clamp-2">{badge.description}</p>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
