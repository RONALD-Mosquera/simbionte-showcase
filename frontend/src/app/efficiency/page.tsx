'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { useRouter } from 'next/navigation';
import { ArrowLeft, SlidersHorizontal, Users, Zap } from 'lucide-react';
import { toast } from 'sonner';

import { Button } from '@/components/ui/button';
import { Dialog } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { DataIngestion } from '@/features/efficiency/components/DataIngestion';
import { SmartQuadrant } from '@/features/efficiency/components/SmartQuadrant';
import { StaffingChart } from '@/features/efficiency/components/StaffingChart';
import { useEfficiencyStore } from '@/stores/efficiencyStore';

function buildHourKeys(openingTime: string, closingTime: string): string[] {
  const openH = Number(openingTime.split(':')[0] ?? 9);
  const closeParts = closingTime.split(':').map(Number);
  let closeH = (closeParts[0] ?? 23) + ((closeParts[1] ?? 0) > 0 ? 1 : 0);
  if (!Number.isFinite(openH) || !Number.isFinite(closeH)) {
    return Array.from({ length: 14 }, (_, i) => `${String(9 + i).padStart(2, '0')}:00`);
  }
  if (closeH <= openH) closeH += 24;
  const span = Math.min(24, Math.max(1, closeH - openH));
  return Array.from({ length: span }, (_, idx) => `${String((openH + idx) % 24).padStart(2, '0')}:00`);
}

export default function EfficiencyPage() {
  const router = useRouter();
  const overview = useEfficiencyStore((state) => state.overview);
  const config = useEfficiencyStore((state) => state.config);
  const kpis = useEfficiencyStore((state) => state.kpis);
  const salesSource = useEfficiencyStore((state) => state.salesSource);
  const isLoading = useEfficiencyStore((state) => state.isLoading);
  const isMutating = useEfficiencyStore((state) => state.isMutating);
  const fetchOverview = useEfficiencyStore((state) => state.fetchOverview);
  const updateConfig = useEfficiencyStore((state) => state.updateConfig);

  const [isConfigOpen, setIsConfigOpen] = useState(false);
  const [modalOpening, setModalOpening] = useState('09:00');
  const [modalClosing, setModalClosing] = useState('23:00');
  const [modalTarget, setModalTarget] = useState('150');
  const [modalEstimates, setModalEstimates] = useState<Record<string, string>>({});

  useEffect(() => {
    void fetchOverview();
  }, [fetchOverview]);

  const openHourKeys = useMemo(
    () => buildHourKeys(modalOpening, modalClosing),
    [modalOpening, modalClosing]
  );

  const handleOpenConfigModal = () => {
    const opening = config?.opening_time || '09:00';
    const closing = config?.closing_time || '23:00';
    const target = config?.target_sales_per_staff_hour ?? 150;
    const rawEstimates = config?.hourly_sales_estimates || {};
    const nextEstimates: Record<string, string> = {};
    for (const key of buildHourKeys(opening, closing)) {
      nextEstimates[key] = rawEstimates[key] !== undefined ? String(rawEstimates[key]) : '';
    }
    setModalOpening(opening);
    setModalClosing(closing);
    setModalTarget(String(target));
    setModalEstimates(nextEstimates);
    setIsConfigOpen(true);
  };

  const handleSaveConfigModal = async (e: React.FormEvent) => {
    e.preventDefault();
    const targetNum = Number(modalTarget);
    if (!Number.isFinite(targetNum) || targetNum < 1) {
      toast.error('El objetivo venta/hora debe ser al menos 1 €.');
      return;
    }
    if (modalOpening === modalClosing) {
      toast.error('La hora de apertura y cierre no pueden coincidir.');
      return;
    }

    const parsedEstimates: Record<string, number> = {};
    for (const key of openHourKeys) {
      const raw = (modalEstimates[key] ?? '').trim();
      if (!raw) continue;
      const num = Number(raw);
      if (!Number.isFinite(num) || num < 0) {
        toast.error(`Valor inválido para las ${key}.`);
        return;
      }
      parsedEstimates[key] = Number(num.toFixed(2));
    }

    try {
      await updateConfig({
        opening_time: modalOpening,
        closing_time: modalClosing,
        target_sales_per_staff_hour: targetNum,
        hourly_sales_estimates: parsedEstimates,
      });
      toast.success('Objetivo y estimaciones por hora guardados');
      setIsConfigOpen(false);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'No se pudo guardar la configuración.');
    }
  };

  const showSkeleton = isLoading && !overview;

  return (
    <div className="container mx-auto p-4 md:p-6 space-y-5 md:space-y-8 max-w-6xl">
      {/* Header */}
      <div className="flex items-start md:items-center gap-3 md:gap-4">
        <Button
          variant="ghost"
          size="icon"
          className="rounded-full shrink-0"
          onClick={() => router.push('/')}
        >
          <ArrowLeft className="h-6 w-6" />
        </Button>
        <div>
          <h1 className="text-2xl md:text-3xl font-bold tracking-tight bg-gradient-to-r from-blue-400 to-blue-200 bg-clip-text text-transparent">
            Eficiencia Operativa
          </h1>
          <p className="text-xs md:text-sm text-muted-foreground mt-1">
            Optimización de turnos y recursos (Smart Staffing).
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 md:gap-6">
        {/* Left Column: Stats */}
        <div className="md:col-span-1 space-y-4">
          <div className="p-4 md:p-6 rounded-xl bg-blue-500/10 border border-blue-500/20 flex flex-col gap-1 md:gap-2">
            <div className="flex items-center gap-2 text-blue-400 text-sm md:text-base font-semibold">
              <Users size={18} className="md:w-5 md:h-5" /> Staff Actual
            </div>
            {showSkeleton ? (
              <div className="h-9 w-20 rounded bg-white/10 animate-pulse" />
            ) : (
              <span className="text-2xl md:text-3xl font-bold">{kpis.current_staff_count}</span>
            )}
            <span className="text-[10px] md:text-xs text-muted-foreground">
              {kpis.active_shifts_count} {kpis.active_shifts_count === 1 ? 'turno configurado' : 'turnos configurados'}
            </span>
          </div>

          <div className="p-4 md:p-6 rounded-xl bg-purple-500/10 border border-purple-500/20 flex flex-col gap-2">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-purple-400 text-sm md:text-base font-semibold">
                <Zap size={18} className="md:w-5 md:h-5" /> Venta/Hora
              </div>
              <span className="text-[10px] px-2 py-0.5 rounded-full bg-purple-500/20 text-purple-200 font-medium">
                {salesSource === 'pos_live'
                  ? 'TPV en vivo'
                  : salesSource === 'manual_estimate'
                    ? 'Estimación'
                    : 'Sin ventas'}
              </span>
            </div>
            {showSkeleton ? (
              <div className="h-9 w-24 rounded bg-white/10 animate-pulse" />
            ) : (
              <span className="text-2xl md:text-3xl font-bold">
                {kpis.avg_sales_per_hour.toFixed(0)}€
              </span>
            )}
            <span className="text-[10px] md:text-xs text-muted-foreground">
              Por empleado (Objetivo: {kpis.target_sales_per_hour.toFixed(0)}€)
            </span>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={handleOpenConfigModal}
              className="mt-1 w-full border-purple-500/30 bg-purple-500/10 hover:bg-purple-500/20 text-purple-200 text-xs gap-1.5"
            >
              <SlidersHorizontal className="w-3.5 h-3.5" />
              Configurar Objetivo y Ventas/Hora
            </Button>
          </div>
        </div>

        {/* Right Column: Main Chart */}
        <div className="md:col-span-2">
          <StaffingChart />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 md:gap-6 mt-6 md:mt-8">
        <DataIngestion />
        <SmartQuadrant />
      </div>

      <Dialog
        isOpen={isConfigOpen}
        onClose={() => setIsConfigOpen(false)}
        title="Configurar Objetivo y Ventas/Hora"
      >
        <form onSubmit={(e) => void handleSaveConfigModal(e)} className="space-y-4">
          <div className="rounded-xl border border-white/10 bg-white/5 p-3 text-xs text-zinc-300">
            {salesSource === 'pos_live' ? (
              <p>
                Origen actual: <strong className="text-emerald-400">TPV en vivo (últimos 30 días)</strong>.
                Las estimaciones manuales se usarán como respaldo si desconectas tu TPV.
              </p>
            ) : (
              <p>
                Origen actual: <strong className="text-indigo-300">Estimación manual por franja</strong>.
                Introduce tus ventas medias esperadas por hora para calcular el personal óptimo (IA).
              </p>
            )}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider">
                Apertura
              </label>
              <Input
                type="time"
                value={modalOpening}
                onChange={(e) => setModalOpening(e.target.value)}
                className="bg-zinc-900 border-white/10 text-white"
                required
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider">
                Cierre
              </label>
              <Input
                type="time"
                value={modalClosing}
                onChange={(e) => setModalClosing(e.target.value)}
                className="bg-zinc-900 border-white/10 text-white"
                required
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider">
                Objetivo (€/emp/h)
              </label>
              <Input
                type="number"
                min={1}
                step="1"
                value={modalTarget}
                onChange={(e) => setModalTarget(e.target.value)}
                className="bg-zinc-900 border-white/10 text-white"
                required
              />
            </div>
          </div>

          <div className="space-y-2">
            <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider block">
              Ventas estimadas por franja horaria (€)
            </label>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 max-h-60 overflow-y-auto pr-1">
              {openHourKeys.map((hourKey) => (
                <div
                  key={hourKey}
                  className="flex items-center gap-2 rounded-lg border border-white/10 bg-zinc-900/70 px-2.5 py-1.5"
                >
                  <span className="text-xs font-mono text-zinc-400 w-11 shrink-0">{hourKey}</span>
                  <Input
                    type="number"
                    min={0}
                    step="10"
                    placeholder="0"
                    value={modalEstimates[hourKey] ?? ''}
                    onChange={(e) =>
                      setModalEstimates((prev) => ({
                        ...prev,
                        [hourKey]: e.target.value,
                      }))
                    }
                    className="h-7 bg-black/40 border-white/10 text-xs text-white px-2"
                  />
                </div>
              ))}
            </div>
          </div>

          <div className="flex items-center justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => setIsConfigOpen(false)}
              className="border-white/10 text-zinc-300"
            >
              Cancelar
            </Button>
            <Button
              type="submit"
              disabled={isMutating}
              className="bg-indigo-600 hover:bg-indigo-500 text-white font-semibold"
            >
              Guardar Configuración
            </Button>
          </div>
        </form>
      </Dialog>
    </div>
  );
}
