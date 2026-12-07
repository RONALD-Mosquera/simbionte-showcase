import { useEffect, useState } from 'react';
import { Card } from '@/components/ui/card';
import { StreakCalendarSkeleton } from '@/components/ui';
import { cn } from '@/lib/utils';
import { Flame } from 'lucide-react';
import { api } from '@/services/apiGateway';
import { toast } from 'sonner';

export function StreakCalendar() {
  const [streakData, setStreakData] = useState<{current: number, history: string[]} | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const fetchData = async () => {
      try {
        setLoading(true);
        const data = await api.getGamificationMetrics();
        setStreakData(data.streak);
      } catch (_error) {
        toast.error("No se pudo sincronizar la racha de actividad con el servidor.");
      } finally {
        setLoading(false);
      }
    };
    fetchData();
  }, []);

  // Generate last 14 days for display in a simple row/grid
  const generateCalendarDays = () => {
    const days = [];
    const today = new Date();
    
    // Create array of last 14 days reverse chronological
    for (let i = 13; i >= 0; i--) {
      const d = new Date(today);
      d.setDate(today.getDate() - i);
      const dateStr = d.toISOString().split('T')[0];
      
      days.push({
        date: d,
        dayName: d.toLocaleDateString('es-ES', { weekday: 'narrow' }),
        dayNumber: d.getDate(),
        isLogged: streakData?.history.some(h => h.startsWith(dateStr)) || false,
        isToday: i === 0
      });
    }
    return days;
  };

  const days = generateCalendarDays();


  return (
    <Card className="p-6">
      {loading ? (
        <StreakCalendarSkeleton />
      ) : (
        <>
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-lg font-semibold flex items-center gap-2">
               📅 Calendario de Racha
            </h3>
            <span className="text-sm text-muted-foreground">{streakData?.current || 0} días seguidos</span>
          </div>

          <div className="grid grid-cols-7 gap-2">

        {days.map((day, idx) => (
          <div 
            key={idx} 
            className={cn(
              "flex flex-col items-center justify-center p-2 rounded-lg border aspect-square transition-all",
              day.isLogged 
                ? "bg-orange-500/10 border-orange-500/30" 
                : "bg-muted/30 border-transparent opacity-50",
              day.isToday && "ring-2 ring-primary ring-offset-2 ring-offset-background"
            )}
          >
             <span className="text-xs text-muted-foreground mb-1 uppercase">{day.dayName}</span>
             <span className="text-lg font-bold">{day.dayNumber}</span>
             
             <div className="mt-1">
               {day.isLogged ? (
                 <Flame size={12} className="text-orange-500 fill-orange-500" />
               ) : (
                 <div className="w-3 h-3 rounded-full bg-muted-foreground/20" />
               )}
             </div>
          </div>
        ))}
      </div>
        </>
      )}
    </Card>
  );
}

