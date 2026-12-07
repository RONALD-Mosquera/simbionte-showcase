import { useEffect, useState } from 'react';
import { Card } from '@/components/ui/card';
import { BadgesGallerySkeleton } from '@/components/ui';
import { cn } from '@/lib/utils';
import { Lock } from 'lucide-react';
import { api } from '@/services/apiGateway';
import { toast } from 'sonner';

interface BadgeItem {
  id: string | number;
  name: string;
  description: string;
  icon?: string | React.ReactNode;
  unlocked?: boolean;
}

export function BadgesGallery() {
  const [badges, setBadges] = useState<BadgeItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const fetchBadges = async () => {
      try {
        setLoading(true);
        const data = await api.getGamificationMetrics();
        setBadges((data.badges || []) as BadgeItem[]);
      } catch {
        toast.error("No se pudieron cargar las insignias y logros.");
      } finally {
        setLoading(false);
      }
    };
    void fetchBadges();
  }, []);

  return (
    <Card className="p-6">
      <h3 className="text-lg font-semibold mb-4 flex items-center gap-2">
        🏆 Sala de Trofeos
      </h3>
      
      {loading ? (
        <BadgesGallerySkeleton count={4} />
      ) : (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          {badges.map(badge => (

          <div 
            key={badge.id}
            className={cn(
              "p-4 rounded-xl border flex flex-col items-center text-center gap-3 transition-all",
              badge.unlocked 
                ? "bg-gradient-to-br from-yellow-500/10 to-transparent border-yellow-500/30"
                : "bg-muted/50 border-muted grayscale opacity-70"
            )}
          >
            <div className={cn(
              "w-12 h-12 flex items-center justify-center text-2xl rounded-full",
              badge.unlocked ? "bg-yellow-500/20 shadow-lg shadow-yellow-500/10" : "bg-muted"
            )}>
              {badge.unlocked ? badge.icon : <Lock size={16} />}
            </div>
            
            <div className="space-y-1">
              <h4 className={cn("text-sm font-bold", badge.unlocked ? "text-foreground" : "text-muted-foreground")}>
                {badge.name}
              </h4>
              <p className="text-[10px] text-muted-foreground leading-tight">
                {badge.description}
              </p>
            </div>
          </div>
        ))}
        </div>
      )}
    </Card>
  );
}

