"use client";

import { useEffect, useState, type ComponentProps } from 'react';
import { Flame } from 'lucide-react';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { Dialog } from '@/components/ui/dialog';
import { StreakCalendar } from './StreakCalendar';
import { MedalsWidget } from './MedalsWidget';
import { api } from '@/services/apiGateway';
import { useAuthStore } from '@/stores/authStore';
import { needsOwnerOnboarding } from '@/lib/authRouting';

type MedalBadge = ComponentProps<typeof MedalsWidget>['badges'][number];

function mapGamificationBadges(rawBadges: unknown): MedalBadge[] {
  if (!Array.isArray(rawBadges)) return [];
  return rawBadges
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map((item, idx) => {
      const categoryRaw = String(item.category || 'savings');
      const category = (
        categoryRaw === 'savings' || categoryRaw === 'consistency' || categoryRaw === 'efficiency'
          ? categoryRaw
          : 'savings'
      ) as MedalBadge['category'];
      return {
        id: String(item.id ?? idx + 1),
        name: String(item.name ?? 'Logro'),
        description: String(item.description ?? ''),
        icon: String(item.icon ?? '🎯'),
        unlocked: Boolean(item.unlocked),
        category,
      };
    });
}

export function StreakHeader() {
  const accessToken = useAuthStore((state) => state.accessToken);
  const user = useAuthStore((state) => state.user);
  const [gamificationState, setGamificationState] = useState<{
    userId?: number;
    streakCount: number;
    bestStreak: number;
    badges: MedalBadge[];
  }>({ streakCount: 0, bestStreak: 0, badges: [] });
  const [isOpen, setIsOpen] = useState(false);

  const canFetchGamification = Boolean(accessToken && !needsOwnerOnboarding(user));

  useEffect(() => {
    if (!canFetchGamification) {
      return;
    }

    let ignore = false;
    const currentUserId = user?.id;
    const fetchGamification = async () => {
      try {
        const res = await api.getGamificationMetrics();
        if (ignore) return;
        const current = res?.streak?.current ?? 0;
        const longest = current;
        setGamificationState({
          userId: currentUserId,
          streakCount: current,
          bestStreak: longest,
          badges: mapGamificationBadges(res?.badges),
        });
      } catch {
        if (!ignore) {
          setGamificationState({
            userId: currentUserId,
            streakCount: 0,
            bestStreak: 0,
            badges: [],
          });
        }
      }
    };

    void fetchGamification();

    const handleRefresh = () => {
      void fetchGamification();
    };
    window.addEventListener('profileUpdated', handleRefresh);
    window.addEventListener('balanceUpdated', handleRefresh);
    return () => {
      ignore = true;
      window.removeEventListener('profileUpdated', handleRefresh);
      window.removeEventListener('balanceUpdated', handleRefresh);
    };
  }, [canFetchGamification, user?.id]);

  const isStateForCurrentUser =
    canFetchGamification && gamificationState.userId === user?.id;
  const streakCount = isStateForCurrentUser ? gamificationState.streakCount : 0;
  const bestStreak = isStateForCurrentUser ? gamificationState.bestStreak : 0;
  const badges = isStateForCurrentUser ? gamificationState.badges : [];

  return (
    <>
    <div onClick={() => setIsOpen(true)}>
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <div className="flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 bg-orange-500/10 border border-orange-500/20 rounded-full cursor-pointer hover:bg-orange-500/20 transition-colors">
            <Flame className="w-4 h-4 text-orange-500 fill-orange-500 animate-pulse" />
            <span className="text-xs sm:text-sm font-bold text-orange-500 font-mono">
              {streakCount}
            </span>
          </div>
        </TooltipTrigger>
        <TooltipContent>
          <p>¡Racha de {streakCount} días! Mejor: {bestStreak}</p>
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
    </div>

    <Dialog isOpen={isOpen} onClose={() => setIsOpen(false)} title="Tu Progreso">
        <div className="space-y-6 pt-2">
            <StreakCalendar />
            <MedalsWidget badges={badges} />
        </div>
    </Dialog>
    </>
  );
}
