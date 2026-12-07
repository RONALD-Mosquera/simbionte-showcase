export interface CostMetric {
  id: string;
  label: string;
  value: number; // Current percentage or value
  target: number; // Target percentage or value
  unit: string; // '%', '€'
  trend: number; // + or - change
  period: string; // 'últimos 30 días', etc.
  hasData?: boolean;
}

export type MenuCategory = 'star' | 'plowhorse' | 'puzzle' | 'dog';

export interface MenuItem {
  id: string;
  name: string;
  categoryName?: string;
  foodCost: number; // € cost
  price: number; // € sale price
  salesVolume: number; // units sold
  margin: number; // (price - foodCost)
  foodCostPct?: number;
  popularity: 'high' | 'low';
  profitability: 'high' | 'low';
  category: MenuCategory;
  image?: string;
}

export interface RecipeIngredientItem {
  id: number;
  inventory_item_id: number;
  inventory_item_name: string;
  gross_quantity: number;
  net_quantity: number;
  waste_pct: number;
  unit: string;
  unit_cost: number;
  ingredient_cost: number;
}

export interface MenuEngineeringRecipe {
  id: number;
  name: string;
  category: string;
  pos_product_name: string;
  is_active: boolean;
  food_cost: number;
  price: number;
  margin: number;
  food_cost_pct: number;
  sales_volume: number;
  popularity: 'high' | 'low';
  profitability: 'high' | 'low';
  bcg_category: MenuCategory;
  ingredients: RecipeIngredientItem[];
}

export interface FoodCostMetricApi {
  id: string;
  label: string;
  value: number;
  target: number;
  unit: string;
  trend: number;
  period: string;
  has_data: boolean;
}

export interface WasteSummary {
  total_cost_eur: number;
  total_quantity: number;
  entries_count: number;
  period_days: number;
}

export interface MenuEngineeringResponse {
  recipes: MenuEngineeringRecipe[];
  food_cost_metric: FoodCostMetricApi;
  waste_summary: WasteSummary;
  insight: string;
  inventory_count: number;
  recipes_count: number;
  invoices_count: number;
}

export interface RecipeIngredientInput {
  inventory_item_id: number;
  gross_quantity?: number;
  net_quantity?: number;
  waste_pct: number;
  unit?: string;
}

export interface RecipeCreatePayload {
  name: string;
  category: string;
  sale_price: number;
  pos_product_name?: string;
  is_active?: boolean;
  ingredients: RecipeIngredientInput[];
}

export interface RecipeDetailResponse {
  id: number;
  name: string;
  category: string;
  price: number;
  food_cost: number;
  margin: number;
  food_cost_pct: number;
  pos_product_name: string;
  is_active: boolean;
  ingredients: RecipeIngredientItem[];
  created_at?: string;
  updated_at?: string;
}

export type WasteReason = 'SPOILAGE' | 'PREP_ERROR' | 'OVERPRODUCTION' | 'DAMAGED' | 'OTHER';

export const WASTE_REASON_OPTIONS: Array<{ value: WasteReason; label: string }> = [
  { value: 'SPOILAGE', label: 'Caducidad / Deterioro' },
  { value: 'PREP_ERROR', label: 'Error de preparación' },
  { value: 'OVERPRODUCTION', label: 'Sobreproducción' },
  { value: 'DAMAGED', label: 'Producto dañado' },
  { value: 'OTHER', label: 'Otro' },
];

export interface WasteLogItem {
  id: number;
  inventory_item_id: number;
  inventory_item_name: string;
  inventory_item_unit: string;
  inventory_item_current_stock: number;
  inventory_item_total_waste: number;
  date: string;
  quantity: number;
  reason: WasteReason;
  reason_display: string;
  notes: string;
  estimated_cost: number;
  created_at: string;
}

export interface WasteLogCreatePayload {
  inventory_item_id: number;
  date?: string;
  quantity: number;
  reason: WasteReason;
  notes?: string;
}

export interface InventoryItemOption {
  id: number;
  name: string;
  sku?: string | null;
  category: string;
  unit: string;
  current_stock: number;
  min_stock_alert: number;
  standard_cost: number | null;
  total_waste: number;
}
