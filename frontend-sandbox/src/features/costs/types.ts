export interface CostMetric {
  id: string;
  label: string;
  value: number; // Current percentage or value
  target: number; // Target percentage or value
  unit: string; // '%', '€'
  trend: number; // + or - change
  period: string; // 'vs last week', etc.
}

export type MenuCategory = 'star' | 'plowhorse' | 'puzzle' | 'dog';

export interface MenuItem {
  id: string;
  name: string;
  foodCost: number; // € cost
  price: number; // € sale price
  salesVolume: number; // units sold
  margin: number; // (price - foodCost)
  popularity: 'high' | 'low';
  profitability: 'high' | 'low';
  category: MenuCategory;
  image?: string;
}
