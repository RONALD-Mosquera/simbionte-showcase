'use client';

import React, { useState } from 'react';
import { Card } from '@/components/ui/card';
import {
  CheckCircle2,
  FileDown,
  Lock,
  Pencil,
  Plus,
  Sparkles,
  Trash2,
  TrendingDown,
  Users,
  Wand2,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Dialog } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { toast } from 'sonner';
import { useAuthStore } from '@/stores/authStore';
import { resolveFeatureFlags } from '@/lib/featureFlags';
import { dispatchTrialExportLockedEvent } from '@/services/api';
import { useEfficiencyStore } from '@/stores/efficiencyStore';
import { useChatStore } from '@/store/chatStore';
import {
  STAFF_ROLE_OPTIONS,
  type StaffRole,
  type StaffShiftItem,
} from '@/features/efficiency/types';

function sanitizeCsvCell(value: unknown): string {
  const raw = String(value ?? '');
  const trimmedStart = raw.replace(/^\s+/, '');
  const safe = /^[=+\-@\t\r\n]/.test(trimmedStart) ? `'${raw}` : raw;
  return `"${safe.replace(/"/g, '""')}"`;
}

interface ShiftFormState {
  staff_label: string;
  role: StaffRole;
  hourly_cost: string;
  start_time: string;
  end_time: string;
  has_split: boolean;
  second_start_time: string;
  second_end_time: string;
}

const DEFAULT_FORM: ShiftFormState = {
  staff_label: '',
  role: 'SALA',
  hourly_cost: '12.00',
  start_time: '12:00',
  end_time: '20:00',
  has_split: false,
  second_start_time: '20:00',
  second_end_time: '00:00',
};

export function SmartQuadrant() {
  const user = useAuthStore((state) => state.user);
  const shifts = useEfficiencyStore((state) => state.shifts);
  const isMutating = useEfficiencyStore((state) => state.isMutating);
  const createShift = useEfficiencyStore((state) => state.createShift);
  const updateShift = useEfficiencyStore((state) => state.updateShift);
  const deleteShift = useEfficiencyStore((state) => state.deleteShift);
  const applyOptimization = useEfficiencyStore((state) => state.applyOptimization);
  const openWithPrompt = useChatStore((state) => state.openWithPrompt);

  const [viewMode, setViewMode] = useState<'original' | 'ai'>('ai');
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingShift, setEditingShift] = useState<StaffShiftItem | null>(null);
  const [form, setForm] = useState<ShiftFormState>(DEFAULT_FORM);

  const hasRestrictedCosts = shifts.some((s) => s.hourly_cost === null || s.saving_eur === null);
  const totalSaving = shifts.reduce((acc, curr) => acc + (curr.saving_eur ?? 0), 0);

  const openCreateModal = () => {
    setEditingShift(null);
    setForm(DEFAULT_FORM);
    setIsModalOpen(true);
  };

  const openEditModal = (shift: StaffShiftItem) => {
    setEditingShift(shift);
    setForm({
      staff_label: shift.staff_label,
      role: shift.role,
      hourly_cost: shift.hourly_cost !== null ? String(shift.hourly_cost) : '',
      start_time: shift.start_time,
      end_time: shift.end_time,
      has_split: Boolean(shift.second_start_time && shift.second_end_time),
      second_start_time: shift.second_start_time || '20:00',
      second_end_time: shift.second_end_time || '00:00',
    });
    setIsModalOpen(true);
  };

  const handleSaveShift = async (e: React.FormEvent) => {
    e.preventDefault();
    const label = form.staff_label.trim();
    if (!label) {
      toast.error('Introduce el nombre o puesto del empleado.');
      return;
    }
    const cost = Number(form.hourly_cost);
    if (!Number.isFinite(cost) || cost < 0) {
      toast.error('El coste por hora debe ser mayor o igual a 0.');
      return;
    }
    if (form.start_time === form.end_time) {
      toast.error('Inicio y fin del tramo 1 no pueden ser iguales.');
      return;
    }
    if (form.has_split && form.second_start_time === form.second_end_time) {
      toast.error('Inicio y fin del tramo 2 no pueden ser iguales.');
      return;
    }

    const payload = {
      staff_label: label,
      role: form.role,
      hourly_cost: cost,
      start_time: form.start_time,
      end_time: form.end_time,
      second_start_time: form.has_split ? form.second_start_time : null,
      second_end_time: form.has_split ? form.second_end_time : null,
      is_active: true,
    };

    try {
      if (editingShift) {
        await updateShift(editingShift.id, payload);
        toast.success('Turno actualizado');
      } else {
        await createShift(payload);
        toast.success('Turno creado');
      }
      setIsModalOpen(false);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'No se pudo guardar el turno.');
    }
  };

  const handleDelete = async (shift: StaffShiftItem) => {
    try {
      await deleteShift(shift.id);
      toast.success(`Turno "${shift.staff_label}" eliminado`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'No se pudo eliminar el turno.');
    }
  };

  const handleApplyAI = async (shift: StaffShiftItem) => {
    try {
      await applyOptimization(shift.id);
      toast.success(`Optimización aplicada a ${shift.staff_label}`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'No se pudo aplicar la optimización.');
    }
  };

  const isOnTrial = user?.subscription_status === 'ON_TRIAL';

  const handleExportCsv = () => {
    if (isOnTrial) {
      dispatchTrialExportLockedEvent({
        code: 'trial_export_locked',
        detail:
          'La exportación CSV de cuadrantes está bloqueada durante los 7 días de Despliegue y Auditoría Inicial.',
        cta_label: 'Activar Plan Completo y Desbloquear Exportaciones Ahora',
        cta_url: '/pricing',
      });
      return;
    }

    if (shifts.length === 0) {
      toast.info('No hay turnos para exportar.');
      return;
    }

    const headers = [
      'Nombre_Empleado',
      'Rol',
      'Coste_Hora_Eur',
      'Inicio_Turno_1',
      'Fin_Turno_1',
      'Inicio_Turno_2',
      'Fin_Turno_2',
    ];

    const rows = shifts.map((shift) => {
      const s1 = viewMode === 'ai' ? shift.optimized_start : shift.start_time;
      const e1 = viewMode === 'ai' ? shift.optimized_end : shift.end_time;
      return [
        sanitizeCsvCell(shift.staff_label),
        sanitizeCsvCell(shift.role_display),
        sanitizeCsvCell(shift.hourly_cost !== null ? shift.hourly_cost.toFixed(2) : 'Restringido'),
        sanitizeCsvCell(s1),
        sanitizeCsvCell(e1),
        sanitizeCsvCell(shift.second_start_time || ''),
        sanitizeCsvCell(shift.second_end_time || ''),
      ].join(',');
    });

    const csvContent = [headers.join(','), ...rows].join('\n');
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.setAttribute('download', `simbionte_cuadrante_${new Date().toISOString().slice(0, 10)}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    toast.success('Cuadrante CSV exportado');
  };

  const handleTalkToAI = () => {
    const savingSummary = hasRestrictedCosts
      ? 'costes restringidos por rol'
      : `ahorro potencial estimado en vista: ${totalSaving.toFixed(2)}€`;
    const prompt =
      shifts.length > 0
        ? `Analiza mis ${shifts.length} turnos actuales del cuadrante (${savingSummary}) y dime qué ajuste horario prioritario recomiendas.`
        : 'No tengo turnos cargados todavía en mi cuadrante. ¿Qué datos necesito registrar para optimizar mis costes laborales?';
    openWithPrompt(prompt, { domain: 'staff' });
  };

  return (
    <>
      <Card className="p-4 md:p-6">
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between mb-4 md:mb-6 gap-3 md:gap-4">
          <div>
            <h3 className="text-base md:text-lg font-bold text-white flex items-center gap-2">
              Comparativa de Cuadrantes
            </h3>
            <p className="text-sm text-zinc-400 mt-1">
              Turnos persistentes y optimización inteligente según curva de ventas
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2 w-full md:w-auto justify-between md:justify-end">
            <div className="flex items-center bg-black/40 p-1 rounded-xl border border-white/5 shadow-inner">
              <button
                type="button"
                onClick={() => setViewMode('original')}
                className={cn(
                  'px-3 py-1.5 md:px-4 md:py-2 text-[10px] md:text-xs font-semibold rounded-lg transition-all',
                  viewMode === 'original'
                    ? 'bg-zinc-800 text-white shadow-sm border border-white/5'
                    : 'text-zinc-500 hover:text-zinc-300'
                )}
              >
                Turnos Actuales
              </button>
              <button
                type="button"
                onClick={() => setViewMode('ai')}
                className={cn(
                  'px-3 py-1.5 md:px-4 md:py-2 text-[10px] md:text-xs font-bold rounded-lg transition-all flex items-center gap-1.5',
                  viewMode === 'ai'
                    ? 'bg-indigo-600 text-white shadow-[0_0_10px_rgba(79,70,229,0.3)] border border-indigo-500/50'
                    : 'text-zinc-500 hover:text-indigo-400'
                )}
              >
                <Sparkles className="w-3 h-3 md:w-3.5 md:h-3.5" />
                Optimización AI
              </button>
            </div>

            <Button
              type="button"
              size="sm"
              onClick={openCreateModal}
              className="bg-emerald-600 hover:bg-emerald-500 text-white font-semibold gap-1.5 h-9"
            >
              <Plus className="w-4 h-4" />
              Añadir Turno
            </Button>
          </div>
        </div>

        {viewMode === 'ai' && shifts.length > 0 && (
          <div className="flex flex-col sm:flex-row gap-2 md:gap-3 mb-4 md:mb-6">
            <div className="flex-1 bg-green-500/10 border border-green-500/20 rounded-xl p-3 flex items-center gap-2 md:gap-3">
              <div className="bg-green-500/20 p-2 rounded-lg shrink-0">
                <CheckCircle2 className="w-4 h-4 md:w-5 md:h-5 text-green-400" />
              </div>
              <div>
                <p className="text-xs md:text-sm font-bold text-green-400">
                  {shifts.length} turnos activos evaluados
                </p>
                <p className="text-[10px] md:text-xs text-green-500/70">
                  Cálculo real sobre tu franja de apertura y ventas
                </p>
              </div>
            </div>
            <div className="flex-1 bg-indigo-500/10 border border-indigo-500/20 rounded-xl p-3 flex items-center gap-2 md:gap-3">
              <div className="bg-indigo-500/20 p-2 rounded-lg shrink-0">
                <TrendingDown className="w-4 h-4 md:w-5 md:h-5 text-indigo-400" />
              </div>
              <div>
                <p className="text-xs md:text-sm font-bold text-indigo-400">
                  Ahorro estimado: {hasRestrictedCosts ? 'Restringido' : `${totalSaving.toFixed(2)}€`}
                </p>
                <p className="text-[10px] md:text-xs text-indigo-300/70">
                  Alineado a la curva de demanda por hora
                </p>
              </div>
            </div>
          </div>
        )}

        {shifts.length === 0 ? (
          <div className="rounded-xl border border-dashed border-white/10 bg-black/20 p-8 text-center space-y-3">
            <Users className="w-8 h-8 text-zinc-500 mx-auto" />
            <p className="text-sm font-semibold text-zinc-300">
              No hay turnos configurados todavía
            </p>
            <p className="text-xs text-zinc-500 max-w-md mx-auto">
              Añade tus turnos manualmente o importa tu archivo CSV/XLSX arriba para calcular la cobertura por hora.
            </p>
            <Button
              type="button"
              size="sm"
              onClick={openCreateModal}
              className="bg-indigo-600 hover:bg-indigo-500 text-white gap-1.5"
            >
              <Plus className="w-4 h-4" />
              Crear Primer Turno
            </Button>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left border-separate border-spacing-y-2 block md:table">
              <thead className="hidden md:table-header-group">
                <tr className="text-zinc-500 uppercase tracking-wider text-xs px-4">
                  <th className="px-4 py-2 font-medium">Rol</th>
                  <th className="px-4 py-2 font-medium">Empleado / Puesto</th>
                  <th className="px-4 py-2 font-medium">Turno Actual</th>
                  <th className="px-4 py-2 font-medium text-indigo-400">
                    {viewMode === 'ai' ? 'Propuesta IA' : 'Coste/h'}
                  </th>
                  <th className="px-4 py-2 font-medium text-right">Impacto</th>
                  <th className="px-4 py-2 font-medium text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="block md:table-row-group space-y-4 md:space-y-0">
                {shifts.map((shift) => (
                  <tr
                    key={shift.id}
                    className={cn(
                      'group transition-colors block md:table-row border border-white/5 md:border-none rounded-xl md:rounded-none overflow-hidden relative',
                      viewMode === 'ai' && shift.status === 'optimized'
                        ? 'bg-indigo-500/5 hover:bg-indigo-500/10'
                        : 'bg-zinc-900/50 hover:bg-zinc-900'
                    )}
                  >
                    <td className="px-4 py-3 md:rounded-l-xl md:border-y md:border-l border-white/5 flex md:table-cell justify-between items-center border-b md:border-b-0">
                      <span className="md:hidden font-medium text-zinc-500 text-xs uppercase">Rol</span>
                      <div className="flex items-center gap-2 text-zinc-300">
                        <Users size={16} className="text-zinc-500" />
                        <span>{shift.role_display}</span>
                      </div>
                    </td>
                    <td className="px-4 py-3 md:border-y border-white/5 text-white font-medium flex md:table-cell justify-between items-center border-b md:border-b-0">
                      <span className="md:hidden font-medium text-zinc-500 text-xs uppercase">Empleado</span>
                      <div>
                        <p>{shift.staff_label}</p>
                        <p className="text-[11px] text-zinc-500 font-normal">
                          {shift.hourly_cost !== null ? `${shift.hourly_cost.toFixed(2)}€/h` : 'Restringido'} · {shift.original_hours}h
                        </p>
                      </div>
                    </td>
                    <td
                      className={cn(
                        'px-4 py-3 md:border-y border-white/5 font-mono flex md:table-cell justify-between items-center border-b md:border-b-0',
                        viewMode === 'ai' && shift.status === 'optimized'
                          ? 'text-zinc-500 line-through decoration-zinc-600'
                          : 'text-zinc-200 font-semibold'
                      )}
                    >
                      <span className="md:hidden font-medium text-zinc-500 text-xs uppercase">
                        Turno Actual
                      </span>
                      <span>{shift.original_hours_label}</span>
                    </td>
                    <td
                      className={cn(
                        'px-4 py-3 md:border-y border-white/5 font-mono relative flex md:table-cell justify-between items-center border-b md:border-b-0',
                        viewMode === 'ai' && shift.status === 'optimized'
                          ? 'text-indigo-300 font-bold bg-indigo-500/5'
                          : 'text-zinc-400'
                      )}
                    >
                      <span className="md:hidden font-medium text-indigo-400 text-xs uppercase">
                        {viewMode === 'ai' ? 'Propuesta IA' : 'Coste/h'}
                      </span>
                      {viewMode === 'ai' && shift.status === 'optimized' && (
                        <div className="hidden md:block absolute left-0 top-1/4 bottom-1/4 w-1 bg-indigo-500 rounded-r-lg shadow-[0_0_10px_rgba(99,102,241,0.5)]" />
                      )}
                      <span>
                        {viewMode === 'ai'
                          ? shift.optimized_hours_label
                          : shift.hourly_cost !== null
                            ? `${shift.hourly_cost.toFixed(2)}€/h`
                            : 'Restringido'}
                      </span>
                    </td>
                    <td className="px-4 py-3 md:border-y border-white/5 text-right flex md:table-cell justify-between items-center border-b md:border-b-0">
                      <span className="md:hidden font-medium text-zinc-500 text-xs uppercase">
                        Impacto
                      </span>
                      {shift.saving_eur === null ? (
                        <span className="text-zinc-500 text-xs font-medium">—</span>
                      ) : viewMode === 'ai' && shift.status === 'optimized' && shift.saving_eur > 0 ? (
                        <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-green-500/20 text-green-400 font-bold text-xs">
                          -{shift.saving_eur.toFixed(2)}€
                        </span>
                      ) : (
                        <span className="text-zinc-600 text-xs font-medium">Óptimo</span>
                      )}
                    </td>
                    <td className="px-4 py-3 md:border-y md:border-r border-white/5 md:rounded-r-xl text-right flex md:table-cell justify-between items-center bg-black/20 md:bg-transparent">
                      <span className="md:hidden font-medium text-zinc-500 text-xs uppercase">
                        Acciones
                      </span>
                      <div className="inline-flex items-center gap-1.5 justify-end">
                        {viewMode === 'ai' && shift.status === 'optimized' && (
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            disabled={isMutating}
                            onClick={() => void handleApplyAI(shift)}
                            className="h-7 px-2 text-[11px] border-indigo-500/40 bg-indigo-500/10 text-indigo-300 hover:bg-indigo-500/20 gap-1"
                          >
                            <Wand2 className="w-3 h-3" />
                            Aplicar IA
                          </Button>
                        )}
                        <Button
                          type="button"
                          size="icon"
                          variant="ghost"
                          disabled={isMutating}
                          onClick={() => openEditModal(shift)}
                          title="Editar turno"
                          className="h-7 w-7 text-zinc-400 hover:text-white"
                        >
                          <Pencil className="w-3.5 h-3.5" />
                        </Button>
                        <Button
                          type="button"
                          size="icon"
                          variant="ghost"
                          disabled={isMutating}
                          onClick={() => void handleDelete(shift)}
                          title="Eliminar turno"
                          className="h-7 w-7 text-zinc-400 hover:text-red-400"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="mt-8 pt-6 border-t border-white/5 flex flex-col sm:flex-row items-center justify-between gap-4 rounded-b-xl">
          {resolveFeatureFlags(user).cfoChat && (
            <Button
              type="button"
              className="w-full sm:w-auto px-6 h-11 rounded-xl bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 text-white shadow-[0_0_15px_rgba(168,85,247,0.4)] transition-all font-bold flex items-center gap-2"
              onClick={handleTalkToAI}
            >
              <Sparkles className="w-4 h-4" />
              Hablar con IA
            </Button>
          )}

          <Button
            type="button"
            className="w-full sm:w-auto px-6 h-11 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white shadow-[0_0_20px_rgba(79,70,229,0.4)] transition-all font-bold flex items-center gap-2"
            onClick={handleExportCsv}
          >
            {isOnTrial ? <Lock className="w-4 h-4" /> : <FileDown className="w-4 h-4" />}
            Exportar CSV ({viewMode === 'ai' ? 'Optimizado' : 'Actual'})
          </Button>
        </div>
      </Card>

      <Dialog
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        title={editingShift ? 'Editar Turno' : 'Añadir Turno'}
      >
        <form onSubmit={(e) => void handleSaveShift(e)} className="space-y-4">
          <div className="space-y-1.5">
            <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider">
              Empleado / Puesto
            </label>
            <Input
              value={form.staff_label}
              onChange={(e) => setForm((f) => ({ ...f, staff_label: e.target.value }))}
              placeholder="Ej. Carlos Chef o Camarero 1"
              className="bg-zinc-900 border-white/10 text-white"
              required
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider">
                Rol / Área
              </label>
              <select
                value={form.role}
                onChange={(e) => setForm((f) => ({ ...f, role: e.target.value as StaffRole }))}
                className="w-full h-10 rounded-md border border-white/10 bg-zinc-900 px-3 text-sm text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
              >
                {STAFF_ROLE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider">
                Coste / Hora (€)
              </label>
              <Input
                type="number"
                min={0}
                step="0.5"
                value={form.hourly_cost}
                onChange={(e) => setForm((f) => ({ ...f, hourly_cost: e.target.value }))}
                className="bg-zinc-900 border-white/10 text-white"
                required
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider">
                Inicio Tramo 1
              </label>
              <Input
                type="time"
                value={form.start_time}
                onChange={(e) => setForm((f) => ({ ...f, start_time: e.target.value }))}
                className="bg-zinc-900 border-white/10 text-white"
                required
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider">
                Fin Tramo 1
              </label>
              <Input
                type="time"
                value={form.end_time}
                onChange={(e) => setForm((f) => ({ ...f, end_time: e.target.value }))}
                className="bg-zinc-900 border-white/10 text-white"
                required
              />
            </div>
          </div>

          <label className="inline-flex items-center gap-2 text-xs text-zinc-300 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={form.has_split}
              onChange={(e) => setForm((f) => ({ ...f, has_split: e.target.checked }))}
              className="rounded border-white/20 bg-zinc-900 text-indigo-600 focus:ring-indigo-500"
            />
            Turno partido (añadir Tramo 2)
          </label>

          {form.has_split && (
            <div className="grid grid-cols-2 gap-3 p-3 rounded-xl bg-black/30 border border-white/5">
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider">
                  Inicio Tramo 2
                </label>
                <Input
                  type="time"
                  value={form.second_start_time}
                  onChange={(e) => setForm((f) => ({ ...f, second_start_time: e.target.value }))}
                  className="bg-zinc-900 border-white/10 text-white"
                  required
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider">
                  Fin Tramo 2
                </label>
                <Input
                  type="time"
                  value={form.second_end_time}
                  onChange={(e) => setForm((f) => ({ ...f, second_end_time: e.target.value }))}
                  className="bg-zinc-900 border-white/10 text-white"
                  required
                />
              </div>
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => setIsModalOpen(false)}
              className="border-white/10 text-zinc-300"
            >
              Cancelar
            </Button>
            <Button
              type="submit"
              disabled={isMutating}
              className="bg-indigo-600 hover:bg-indigo-500 text-white font-semibold"
            >
              {editingShift ? 'Guardar Cambios' : 'Crear Turno'}
            </Button>
          </div>
        </form>
      </Dialog>
    </>
  );
}
