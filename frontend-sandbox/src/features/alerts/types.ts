export type AlertPriority = 'high' | 'medium' | 'low';
export type AlertType = 'risk' | 'opportunity' | 'warning';

export interface Alert {
  id: string;
  title: string;
  description: string;
  amount: number; // Impacto económico estimado
  currency: string;
  priority: AlertPriority;
  type: AlertType;
  date: string;
  actionLabel: string;
  category: 'personal' | 'costes' | 'fiscal' | 'inventario';
}
