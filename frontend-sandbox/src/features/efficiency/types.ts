export interface StaffMetric {
  hour: string; // "13:00", "14:00"
  sales: number; // Ventas reales/estimadas
  staffScheduled: number; // Personas en turno
  staffOptimized: number; // Personas recomendadas por IA
  efficiency: number; // Ventas por staff
  status: 'optimal' | 'overstaffed' | 'understaffed';
}

export interface SupplyMetric {
  id: string;
  name: string;
  currentUsage: number;
  targetUsage: number;
  unit: string;
  trend: 'up' | 'down' | 'stable';
  cost: number;
}
