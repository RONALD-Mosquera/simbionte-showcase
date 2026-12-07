"use client";

import { Flame } from 'lucide-react';
import { USER_STREAK, BADGES } from '../data';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { Dialog } from '@/components/ui/dialog';
import { StreakCalendar } from './StreakCalendar';
import { MedalsWidget } from './MedalsWidget';
import { useState } from 'react';

export function StreakHeader() {
  const streak = USER_STREAK;
  const badges = BADGES;
  const [isOpen, setIsOpen] = useState(false);

  return (
    <>
    <div onClick={() => setIsOpen(true)}>
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <div className="flex items-center gap-1.5 px-3 py-1.5 bg-orange-500/10 border border-orange-500/20 rounded-full cursor-pointer hover:bg-orange-500/20 transition-colors">
            <Flame className="w-4 h-4 text-orange-500 fill-orange-500 animate-pulse" />
            <span className="text-sm font-bold text-orange-500 font-mono">
              {streak.current}
            </span>
          </div>
        </TooltipTrigger>
        <TooltipContent>
          <p>¡Racha de {streak.current} días! Mejor: {streak.best}</p>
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
