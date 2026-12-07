import { StaffMetric } from './types';

export const STAFF_METRICS: StaffMetric[] = [
  { hour: '12:00', sales: 150, staffScheduled: 2, staffOptimized: 2, efficiency: 75, status: 'optimal' },
  { hour: '13:00', sales: 450, staffScheduled: 3, staffOptimized: 4, efficiency: 150, status: 'understaffed' },
  { hour: '14:00', sales: 800, staffScheduled: 4, staffOptimized: 6, efficiency: 200, status: 'understaffed' },
  { hour: '15:00', sales: 600, staffScheduled: 5, staffOptimized: 5, efficiency: 120, status: 'optimal' },
  { hour: '16:00', sales: 100, staffScheduled: 4, staffOptimized: 2, efficiency: 25, status: 'overstaffed' },
  { hour: '17:00', sales: 50, staffScheduled: 3, staffOptimized: 1, efficiency: 16, status: 'overstaffed' },
];

export const SUPPLY_METRICS: import('./types').SupplyMetric[] = [
  { id: '1', name: 'Electricidad', currentUsage: 450, targetUsage: 400, unit: 'kWh', trend: 'up', cost: 135 },
  { id: '2', name: 'Agua', currentUsage: 25, targetUsage: 28, unit: 'm3', trend: 'down', cost: 45 },
  { id: '3', name: 'Gas', currentUsage: 120, targetUsage: 110, unit: 'm3', trend: 'stable', cost: 89 },
];
