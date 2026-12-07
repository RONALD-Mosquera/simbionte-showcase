import { Streak, Badge } from './types';

// Helper to generate last 30 days mock history
const generateHistory = () => {
  const dates = [];
  const today = new Date();
  for (let i = 0; i < 30; i++) {
    const d = new Date(today);
    d.setDate(today.getDate() - i);
    // Randomly skip some days to make it realistic, but keep streak
    if (i < 12 || Math.random() > 0.3) {
      dates.push(d.toISOString().split('T')[0]);
    }
  }
  return dates;
};

export const USER_STREAK: Streak = {
  current: 12,
  best: 15,
  lastLogDate: new Date().toISOString(),
  history: generateHistory(),
};

export const BADGES: Badge[] = [
  {
    id: '1',
    name: 'Cazador de Gastos',
    description: 'Redujiste el Food Cost por debajo del 30% durante una semana.',
    icon: '🎯',
    unlocked: true,
    unlockedDate: '2025-12-15',
    category: 'savings',
  },
  {
    id: '2',
    name: 'Caja Perfecta',
    description: 'Cuadraste la caja sin errores durante 30 días seguidos.',
    icon: '💎',
    unlocked: true,
    unlockedDate: '2026-01-10',
    category: 'consistency',
  },
  {
    id: '3',
    name: 'Maestro de Turnos',
    description: 'Lograste un 95% de eficiencia en la gestión de personal.',
    icon: '⚡',
    unlocked: false,
    category: 'efficiency',
  },
  {
    id: '4',
    name: 'Lobo de Wall Street',
    description: 'Aumentaste el margen neto un 5% en un mes.',
    icon: '🚀',
    unlocked: false,
    category: 'savings',
  },
];
