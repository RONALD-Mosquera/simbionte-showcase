import { CostMetric, MenuItem } from './types';

export const FOOD_COST_METRIC: CostMetric = {
  id: 'food-cost',
  label: 'Food Cost Global',
  value: 32.5,
  target: 30.0,
  unit: '%',
  trend: +1.2,
  period: 'vs mes anterior',
};

export const MENU_ITEMS: MenuItem[] = [
  {
    id: '1',
    name: 'Hamburguesa Trufada',
    foodCost: 4.5,
    price: 16.5,
    salesVolume: 450,
    margin: 12.0,
    popularity: 'high',
    profitability: 'high',
    category: 'star',
  },
  {
    id: '2',
    name: 'Patatas Bravas',
    foodCost: 1.2,
    price: 8.5,
    salesVolume: 600,
    margin: 7.3,
    popularity: 'high',
    profitability: 'low', // Margen unitario bajo aunque % bueno, asumimos lógica simple para demo
    category: 'plowhorse',
  },
  {
    id: '3',
    name: 'Entrecot Premium',
    foodCost: 18.0,
    price: 28.0,
    salesVolume: 40,
    margin: 10.0,
    popularity: 'low',
    profitability: 'high', // Margen unitario alto pero se vende poco
    category: 'puzzle',
  },
  {
    id: '4',
    name: 'Ensalada Mixta',
    foodCost: 3.0,
    price: 9.0,
    salesVolume: 25,
    margin: 6.0,
    popularity: 'low',
    profitability: 'low',
    category: 'dog',
  },
  {
    id: '5',
    name: 'Risotto de Setas',
    foodCost: 3.8,
    price: 14.5,
    salesVolume: 320,
    margin: 10.7,
    popularity: 'high',
    profitability: 'high',
    category: 'star',
  },
];
