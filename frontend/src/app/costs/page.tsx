'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useRouter } from 'next/navigation';
import {
  AlertTriangle,
  ArrowLeft,
  ChefHat,
  Plus,
  RefreshCw,
  ScanLine,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';

import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { FoodCostGauge } from '@/features/costs/components/FoodCostGauge';
import { MenuMatrix } from '@/features/costs/components/MenuMatrix';
import {
  CostMetric,
  InventoryItemOption,
  MenuEngineeringResponse,
  MenuItem,
  WASTE_REASON_OPTIONS,
  WasteLogItem,
  WasteReason,
} from '@/features/costs/types';
import { api } from '@/services/apiGateway';
import { useChatStore } from '@/store/chatStore';
import { useAuthStore } from '@/stores/authStore';
import { resolveFeatureFlags } from '@/lib/featureFlags';

interface RecipeFormIngredient {
  inventory_item_id: string;
  net_quantity: string;
  waste_pct: string;
}

const EMPTY_METRIC: CostMetric = {
  id: 'food-cost',
  label: 'Food Cost Global',
  value: 0,
  target: 30,
  unit: '%',
  trend: 0,
  period: 'últimos 30 días',
  hasData: false,
};

export default function CostsPage() {
  const router = useRouter();
  const user = useAuthStore((state) => state.user);
  const flags = resolveFeatureFlags(user);
  const openWithPrompt = useChatStore((state) => state.openWithPrompt);

  const [overview, setOverview] = useState<MenuEngineeringResponse | null>(null);
  const [wasteLogs, setWasteLogs] = useState<WasteLogItem[]>([]);
  const [inventoryItems, setInventoryItems] = useState<InventoryItemOption[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Modal: Nuevo Escandallo
  const [isRecipeModalOpen, setIsRecipeModalOpen] = useState(false);
  const [recipeName, setRecipeName] = useState('');
  const [recipeCategory, setRecipeCategory] = useState('Principales');
  const [recipePrice, setRecipePrice] = useState('');
  const [recipePosName, setRecipePosName] = useState('');
  const [recipeIngredients, setRecipeIngredients] = useState<RecipeFormIngredient[]>([
    { inventory_item_id: '', net_quantity: '', waste_pct: '0' },
  ]);

  // Modal: Registrar Merma
  const [isWasteModalOpen, setIsWasteModalOpen] = useState(false);
  const [wasteItemId, setWasteItemId] = useState('');
  const [wasteQuantity, setWasteQuantity] = useState('');
  const [wasteReason, setWasteReason] = useState<WasteReason>('SPOILAGE');
  const [wasteDate, setWasteDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [wasteNotes, setWasteNotes] = useState('');

  const loadData = useCallback(async () => {
    setIsLoading(true);
    setErrorMessage(null);
    try {
      const [menuRes, logsRes, invRes] = await Promise.all([
        api.getMenuEngineering(),
        api.getWasteLogs(),
        api.getInventoryItems(),
      ]);
      setOverview(menuRes);
      setWasteLogs(logsRes);
      setInventoryItems(invRes);
    } catch (err) {
      const msg =
        err instanceof Error ? err.message : 'No se pudieron cargar los datos de costes.';
      setErrorMessage(msg);
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const gaugeMetric: CostMetric = useMemo(() => {
    if (!overview) return EMPTY_METRIC;
    const m = overview.food_cost_metric;
    return {
      id: m.id,
      label: m.label,
      value: m.value,
      target: m.target,
      unit: m.unit,
      trend: m.trend,
      period: m.period,
      hasData: m.has_data,
    };
  }, [overview]);

  const matrixItems: MenuItem[] = useMemo(() => {
    if (!overview) return [];
    return overview.recipes.map((r) => ({
      id: String(r.id),
      name: r.name,
      categoryName: r.category,
      foodCost: r.food_cost,
      price: r.price,
      salesVolume: r.sales_volume,
      margin: r.margin,
      foodCostPct: r.food_cost_pct,
      popularity: r.popularity,
      profitability: r.profitability,
      category: r.bcg_category,
    }));
  }, [overview]);

  const openRecipeModal = () => {
    const defaultItemId = inventoryItems[0]?.id ? String(inventoryItems[0].id) : '';
    setRecipeName('');
    setRecipeCategory('Principales');
    setRecipePrice('');
    setRecipePosName('');
    setRecipeIngredients([{ inventory_item_id: defaultItemId, net_quantity: '', waste_pct: '0' }]);
    setIsRecipeModalOpen(true);
  };

  const openWasteModal = () => {
    const defaultItemId = inventoryItems[0]?.id ? String(inventoryItems[0].id) : '';
    setWasteItemId(defaultItemId);
    setWasteQuantity('');
    setWasteReason('SPOILAGE');
    setWasteDate(new Date().toISOString().slice(0, 10));
    setWasteNotes('');
    setIsWasteModalOpen(true);
  };

  const handleAddIngredientRow = () => {
    const defaultItemId = inventoryItems[0]?.id ? String(inventoryItems[0].id) : '';
    setRecipeIngredients((prev) => [
      ...prev,
      { inventory_item_id: defaultItemId, net_quantity: '', waste_pct: '0' },
    ]);
  };

  const handleRemoveIngredientRow = (index: number) => {
    setRecipeIngredients((prev) => prev.filter((_, idx) => idx !== index));
  };

  const handleIngredientChange = (
    index: number,
    field: keyof RecipeFormIngredient,
    value: string
  ) => {
    setRecipeIngredients((prev) =>
      prev.map((row, idx) => (idx === index ? { ...row, [field]: value } : row))
    );
  };

  const handleCreateRecipe = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedName = recipeName.trim();
    const salePrice = Number(recipePrice);
    if (!trimmedName) {
      toast.error('Indica el nombre del plato.');
      return;
    }
    if (!Number.isFinite(salePrice) || salePrice < 0.01) {
      toast.error('El precio de venta debe ser mayor que 0 €.');
      return;
    }

    const parsedIngredients = recipeIngredients
      .filter((row) => row.inventory_item_id && row.net_quantity)
      .map((row) => ({
        inventory_item_id: Number(row.inventory_item_id),
        net_quantity: Number(row.net_quantity),
        waste_pct: Number(row.waste_pct || '0'),
      }));

    if (
      parsedIngredients.length === 0 ||
      parsedIngredients.some(
        (ing) =>
          !Number.isFinite(ing.inventory_item_id) ||
          !Number.isFinite(ing.net_quantity) ||
          ing.net_quantity <= 0 ||
          !Number.isFinite(ing.waste_pct) ||
          ing.waste_pct < 0 ||
          ing.waste_pct > 99
      )
    ) {
      toast.error('Añade al menos un ingrediente válido con cantidad > 0 y merma entre 0% y 99%.');
      return;
    }

    setIsSubmitting(true);
    try {
      await api.createRecipe({
        name: trimmedName,
        category: recipeCategory.trim() || 'General',
        sale_price: salePrice,
        pos_product_name: recipePosName.trim(),
        ingredients: parsedIngredients,
      });
      toast.success(`Escandallo "${trimmedName}" guardado`);
      setIsRecipeModalOpen(false);
      await loadData();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'No se pudo guardar el escandallo.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleDeleteRecipe = async (recipeId: string) => {
    const idNum = Number(recipeId);
    if (!Number.isFinite(idNum)) return;
    try {
      await api.deleteRecipe(idNum);
      toast.success('Escandallo eliminado');
      await loadData();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'No se pudo eliminar el escandallo.');
    }
  };

  const handleCreateWasteLog = async (e: React.FormEvent) => {
    e.preventDefault();
    const itemIdNum = Number(wasteItemId);
    const qtyNum = Number(wasteQuantity);
    if (!Number.isFinite(itemIdNum) || itemIdNum <= 0) {
      toast.error('Selecciona una materia prima.');
      return;
    }
    if (!Number.isFinite(qtyNum) || qtyNum <= 0) {
      toast.error('La cantidad debe ser mayor que 0.');
      return;
    }

    setIsSubmitting(true);
    try {
      await api.createWasteLog({
        inventory_item_id: itemIdNum,
        date: wasteDate,
        quantity: qtyNum,
        reason: wasteReason,
        notes: wasteNotes.trim(),
      });
      toast.success('Merma registrada e inventario actualizado');
      setIsWasteModalOpen(false);
      await loadData();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'No se pudo registrar la merma.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const showSkeleton = isLoading && !overview;

  return (
    <div className="container mx-auto py-2 sm:p-4 md:p-6 space-y-8 max-w-6xl">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <Button
            variant="ghost"
            size="icon"
            className="rounded-full shrink-0"
            onClick={() => router.push('/')}
          >
            <ArrowLeft className="h-6 w-6" />
          </Button>
          <div>
            <h1 className="text-2xl md:text-3xl font-bold tracking-tight bg-gradient-to-r from-emerald-400 to-emerald-200 bg-clip-text text-transparent">
              Gestión de Costes y Escandallos
            </h1>
            <p className="text-muted-foreground mt-1">
              Optimiza tu materia prima, mermas reales y margen de carta con datos verificados.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {flags.cfoChat && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() =>
                openWithPrompt(
                  'Analiza mi food cost actual, los escandallos de la carta y el impacto de las mermas registradas en los últimos 30 días.',
                  { domain: 'inventory' }
                )
              }
              className="border-violet-500/30 bg-violet-500/10 text-violet-200 hover:bg-violet-500/20 hover:text-white gap-1.5"
            >
              <Sparkles className="w-3.5 h-3.5 text-[#00FF66]" />
              Consultar al CFO IA
            </Button>
          )}
          <Button
            variant="outline"
            size="sm"
            onClick={openWasteModal}
            disabled={inventoryItems.length === 0 || showSkeleton}
            className="border-amber-500/30 text-amber-300 hover:bg-amber-500/10"
          >
            <AlertTriangle className="w-4 h-4 mr-1.5" />
            Registrar Merma
          </Button>
          <Button
            size="sm"
            onClick={openRecipeModal}
            disabled={inventoryItems.length === 0 || showSkeleton}
            className="bg-emerald-600 hover:bg-emerald-500 text-white"
          >
            <Plus className="w-4 h-4 mr-1.5" />
            Nuevo Escandallo
          </Button>
        </div>
      </div>

      {errorMessage && (
        <Card className="p-4 border-red-500/30 bg-red-500/10 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
          <p className="text-sm text-red-300">{errorMessage}</p>
          <Button variant="outline" size="sm" onClick={() => void loadData()}>
            <RefreshCw className="w-4 h-4 mr-1.5" />
            Reintentar
          </Button>
        </Card>
      )}

      {showSkeleton ? (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
          <div className="md:col-span-1 space-y-6">
            <div className="h-56 rounded-2xl bg-white/5 animate-pulse" />
            <div className="h-32 rounded-2xl bg-white/5 animate-pulse" />
          </div>
          <div className="md:col-span-2 h-80 rounded-2xl bg-white/5 animate-pulse" />
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
          {/* Left Column: KPI Gauge, Insight IA & Waste Summary */}
          <div className="md:col-span-1 space-y-6">
            <FoodCostGauge metric={gaugeMetric} />

            {/* Deterministic Insight */}
            <div className="relative p-5 rounded-2xl bg-white/5 border border-white/5 backdrop-blur-sm overflow-hidden group">
              <div className="absolute -right-4 -top-4 w-20 h-20 bg-emerald-500/10 rounded-full blur-2xl group-hover:bg-emerald-500/20 transition-all" />

              <div className="relative z-10 flex items-start gap-3">
                <div className="p-2 rounded-lg bg-emerald-500/20 text-emerald-400 shrink-0">
                  <Sparkles size={18} />
                </div>
                <div className="space-y-1">
                  <h4 className="font-bold text-sm text-foreground flex items-center gap-2">
                    Diagnóstico de Costes
                  </h4>
                  <p className="text-sm text-zinc-400 leading-relaxed">
                    {overview?.insight ||
                      'Sube tus facturas en el Escáner OCR o registra un escandallo para obtener recomendaciones.'}
                  </p>
                </div>
              </div>
            </div>

            {/* Waste Summary */}
            <Card className="p-5 bg-white/5 border-white/10 space-y-3">
              <div className="flex items-center justify-between">
                <h4 className="text-sm font-semibold text-foreground">
                  Mermas Últimos 30 Días
                </h4>
                <span className="text-xs font-mono text-amber-400">
                  {overview?.waste_summary.entries_count ?? 0} reg.
                </span>
              </div>
              <div className="flex items-baseline justify-between">
                <span className="text-2xl font-bold text-amber-300">
                  {(overview?.waste_summary.total_cost_eur ?? 0).toFixed(2)} €
                </span>
                <span className="text-xs text-zinc-400 font-mono">
                  {(overview?.waste_summary.total_quantity ?? 0).toFixed(2)} kg/ud
                </span>
              </div>
              {wasteLogs.length > 0 && (
                <div className="pt-2 border-t border-white/10 space-y-2 max-h-48 overflow-y-auto">
                  {wasteLogs.slice(0, 5).map((log) => (
                    <div
                      key={log.id}
                      className="flex items-center justify-between text-xs bg-black/30 px-2.5 py-1.5 rounded-lg"
                    >
                      <div className="min-w-0 pr-2">
                        <p className="font-medium text-zinc-200 truncate">
                          {log.inventory_item_name}
                        </p>
                        <p className="text-[11px] text-zinc-400">
                          {log.reason_display} · {log.date}
                        </p>
                      </div>
                      <div className="text-right shrink-0 font-mono">
                        <p className="text-amber-300">-{log.estimated_cost.toFixed(2)} €</p>
                        <p className="text-[11px] text-zinc-400">
                          {log.quantity} {log.inventory_item_unit}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>

          {/* Right Column: Menu Matrix or Actionable Empty State */}
          <div className="md:col-span-2 space-y-6">
            {matrixItems.length === 0 ? (
              <Card className="p-8 border border-dashed border-white/15 bg-white/[0.02] flex flex-col items-center text-center space-y-4">
                <div className="p-3 rounded-2xl bg-emerald-500/15 text-emerald-400">
                  <ChefHat className="w-8 h-8" />
                </div>
                <div className="space-y-1.5 max-w-md">
                  <h3 className="text-lg font-semibold text-foreground">
                    {inventoryItems.length === 0
                      ? 'Sin materias primas ni escandallos registrados'
                      : 'Aún no tienes escandallos en tu carta'}
                  </h3>
                  <p className="text-sm text-zinc-400">
                    {inventoryItems.length === 0
                      ? 'Escanea tu primera factura de proveedor para poblar automáticamente tus ingredientes y costes reales por kilo/litro/unidad.'
                      : `Tienes ${inventoryItems.length} ingrediente(s) en inventario listos para crear tu primer escandallo y activar la Matriz BCG.`}
                  </p>
                </div>
                <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
                  <Button
                    variant="outline"
                    onClick={() => router.push('/scanner')}
                    className="border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/10"
                  >
                    <ScanLine className="w-4 h-4 mr-2" />
                    Ir al Escáner OCR
                  </Button>
                  {inventoryItems.length > 0 && (
                    <Button
                      onClick={openRecipeModal}
                      className="bg-emerald-600 hover:bg-emerald-500 text-white"
                    >
                      <Plus className="w-4 h-4 mr-2" />
                      Crear Primer Escandallo
                    </Button>
                  )}
                </div>
              </Card>
            ) : (
              <MenuMatrix items={matrixItems} onDeleteRecipe={handleDeleteRecipe} />
            )}
          </div>
        </div>
      )}

      {/* Modal: Nuevo Escandallo */}
      <Dialog
        isOpen={isRecipeModalOpen}
        onClose={() => setIsRecipeModalOpen(false)}
        title="Nuevo Escandallo / Receta"
      >
        <form onSubmit={handleCreateRecipe} className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="space-y-1">
              <label className="text-xs text-zinc-400">Nombre del plato *</label>
              <Input
                value={recipeName}
                onChange={(e) => setRecipeName(e.target.value)}
                placeholder="Ej. Solomillo Trufado"
                required
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs text-zinc-400">Categoría</label>
              <Input
                value={recipeCategory}
                onChange={(e) => setRecipeCategory(e.target.value)}
                placeholder="Ej. Carnes"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs text-zinc-400">Precio de venta (€) *</label>
              <Input
                type="number"
                step="0.01"
                min="0.01"
                value={recipePrice}
                onChange={(e) => setRecipePrice(e.target.value)}
                placeholder="18.50"
                required
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs text-zinc-400">Nombre en TPV (opcional)</label>
              <Input
                value={recipePosName}
                onChange={(e) => setRecipePosName(e.target.value)}
                placeholder="Si difiere en tickets TPV"
              />
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <label className="text-xs font-semibold text-zinc-300 uppercase tracking-wider">
                Ingredientes del Escandallo
              </label>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleAddIngredientRow}
              >
                <Plus className="w-3.5 h-3.5 mr-1" />
                Añadir ingrediente
              </Button>
            </div>

            <div className="space-y-2 max-h-56 overflow-y-auto pr-1">
              {recipeIngredients.map((ing, idx) => (
                <div
                  key={idx}
                  className="grid grid-cols-12 gap-2 items-center bg-white/5 p-2.5 rounded-lg"
                >
                  <div className="col-span-5">
                    <select
                      value={ing.inventory_item_id}
                      onChange={(e) =>
                        handleIngredientChange(idx, 'inventory_item_id', e.target.value)
                      }
                      className="w-full h-9 rounded-md border border-white/10 bg-[#121212] px-2 text-xs text-foreground"
                      required
                    >
                      <option value="">Selecciona materia prima...</option>
                      {inventoryItems.map((item) => (
                        <option key={item.id} value={String(item.id)}>
                          {item.name} ({item.unit} ·{' '}
                          {item.standard_cost !== null ? `${item.standard_cost.toFixed(2)}€` : 'sin coste'})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="col-span-3">
                    <Input
                      type="number"
                      step="0.001"
                      min="0.0001"
                      placeholder="Cant. neta"
                      value={ing.net_quantity}
                      onChange={(e) =>
                        handleIngredientChange(idx, 'net_quantity', e.target.value)
                      }
                      required
                    />
                  </div>
                  <div className="col-span-3">
                    <Input
                      type="number"
                      step="0.1"
                      min="0"
                      max="99"
                      placeholder="% Merma"
                      value={ing.waste_pct}
                      onChange={(e) =>
                        handleIngredientChange(idx, 'waste_pct', e.target.value)
                      }
                    />
                  </div>
                  <div className="col-span-1 flex justify-end">
                    {recipeIngredients.length > 1 && (
                      <button
                        type="button"
                        onClick={() => handleRemoveIngredientRow(idx)}
                        className="p-1.5 text-red-400 hover:bg-red-500/10 rounded"
                        title="Quitar línea"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => setIsRecipeModalOpen(false)}
            >
              Cancelar
            </Button>
            <Button
              type="submit"
              disabled={isSubmitting}
              className="bg-emerald-600 hover:bg-emerald-500 text-white"
            >
              {isSubmitting ? 'Guardando...' : 'Guardar Escandallo'}
            </Button>
          </div>
        </form>
      </Dialog>

      {/* Modal: Registrar Merma */}
      <Dialog
        isOpen={isWasteModalOpen}
        onClose={() => setIsWasteModalOpen(false)}
        title="Registrar Merma de Inventario"
      >
        <form onSubmit={handleCreateWasteLog} className="space-y-4">
          <div className="space-y-1">
            <label className="text-xs text-zinc-400">Materia prima *</label>
            <select
              value={wasteItemId}
              onChange={(e) => setWasteItemId(e.target.value)}
              className="w-full h-10 rounded-md border border-white/10 bg-[#121212] px-3 text-sm text-foreground"
              required
            >
              <option value="">Selecciona materia prima...</option>
              {inventoryItems.map((item) => (
                <option key={item.id} value={String(item.id)}>
                  {item.name} (Stock: {item.current_stock} {item.unit})
                </option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="space-y-1">
              <label className="text-xs text-zinc-400">Cantidad *</label>
              <Input
                type="number"
                step="0.001"
                min="0.001"
                value={wasteQuantity}
                onChange={(e) => setWasteQuantity(e.target.value)}
                placeholder="1.500"
                required
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs text-zinc-400">Motivo *</label>
              <select
                value={wasteReason}
                onChange={(e) => setWasteReason(e.target.value as WasteReason)}
                className="w-full h-10 rounded-md border border-white/10 bg-[#121212] px-2.5 text-sm text-foreground"
              >
                {WASTE_REASON_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-1">
              <label className="text-xs text-zinc-400">Fecha</label>
              <Input
                type="date"
                value={wasteDate}
                onChange={(e) => setWasteDate(e.target.value)}
                required
              />
            </div>
          </div>

          <div className="space-y-1">
            <label className="text-xs text-zinc-400">Notas (opcional)</label>
            <Input
              value={wasteNotes}
              onChange={(e) => setWasteNotes(e.target.value)}
              placeholder="Ej. Producto caducado en cámara 1"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => setIsWasteModalOpen(false)}
            >
              Cancelar
            </Button>
            <Button
              type="submit"
              disabled={isSubmitting}
              className="bg-amber-600 hover:bg-amber-500 text-white"
            >
              {isSubmitting ? 'Registrando...' : 'Registrar Merma'}
            </Button>
          </div>
        </form>
      </Dialog>
    </div>
  );
}
