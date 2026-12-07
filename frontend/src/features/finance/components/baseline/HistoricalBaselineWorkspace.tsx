'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Calculator,
  CheckCircle2,
  Copy,
  Download,
  FileSpreadsheet,
  Gauge,
  Link2,
  Loader2,
  Mail,
  MessageCircle,
  RefreshCw,
  Save,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Dialog } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui';
import { useAuthStore } from '@/stores/authStore';
import { useBaselineStore } from '@/stores/baselineStore';
import type { AdvisorBaselineLink } from '@/services/api';
import { api } from '@/services/apiGateway';
import {
  computeMonthKPIs,
  diffMonthsCells,
  formatEur,
  parseLocaleDecimal,
} from '@/features/finance/baseline/baselineUtils';
import { BaselineSpreadsheetGrid } from './BaselineSpreadsheetGrid';
import { ExcelPreviewBanner } from './ExcelPreviewBanner';
import { AhaMarginCard } from './AhaMarginCard';
import { cn } from '@/lib/utils';

interface HistoricalBaselineWorkspaceProps {
  isOnboardingMode?: boolean;
  initialTab?: string | null;
}

export function HistoricalBaselineWorkspace({
  isOnboardingMode = false,
  initialTab = null,
}: HistoricalBaselineWorkspaceProps) {
  const user = useAuthStore((state) => state.user);
  const isStaffReadOnly = user?.role === 'STAFF';
  const restaurantName = user?.restaurant?.name || 'mi restaurante';

  const {
    historicalOnboardingStatus,
    draftMonths,
    previewMonths,
    previewFileSha256,
    warnings,
    cellErrors,
    summary,
    nudgesGenerated,
    isDirty,
    isLoading,
    isSaving,
    isImporting,
    showAhaMoment,
    fetchBaseline,
    updateCell,
    saveDraft,
    confirmBaseline,
    runQuickEstimate,
    downloadTemplate,
    uploadExcelForPreview,
    applyExcelPreview,
    discardExcelPreview,
    recalculate,
    dismissAhaMoment,
  } = useBaselineStore();

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [isDraggingFile, setIsDraggingFile] = useState(false);

  // Quick estimate modal state
  const [quickModalOpen, setQuickModalOpen] = useState(false);
  const [quickSales, setQuickSales] = useState('28000');
  const [quickStaff, setQuickStaff] = useState('5');

  // Accountant / Advisor Magic Link modal state
  const [accountantModalOpen, setAccountantModalOpen] = useState(false);
  const [copiedMsg, setCopiedMsg] = useState(false);
  const [copiedLink, setCopiedLink] = useState(false);
  const [advisorLabel, setAdvisorLabel] = useState('');
  const [advisorLinks, setAdvisorLinks] = useState<AdvisorBaselineLink[]>([]);
  const [isLoadingAdvisorLinks, setIsLoadingAdvisorLinks] = useState(false);
  const [isCreatingAdvisorLink, setIsCreatingAdvisorLink] = useState(false);
  const [revokingLinkId, setRevokingLinkId] = useState<string | null>(null);
  const [createdAdvisorUrl, setCreatedAdvisorUrl] = useState<string | null>(null);
  const autoOpenedAdvisorRef = useRef(false);

  const loadAdvisorLinks = useCallback(async () => {
    if (isStaffReadOnly) return;
    setIsLoadingAdvisorLinks(true);
    try {
      const links = await api.listAdvisorBaselineLinks();
      setAdvisorLinks(links);
    } catch {
      // No bloquear la UI principal si falla la carga de historial
    } finally {
      setIsLoadingAdvisorLinks(false);
    }
  }, [isStaffReadOnly]);

  useEffect(() => {
    void fetchBaseline();
  }, [fetchBaseline]);

  useEffect(() => {
    if (initialTab === 'advisor' && !isStaffReadOnly && !autoOpenedAdvisorRef.current) {
      autoOpenedAdvisorRef.current = true;
      setAccountantModalOpen(true);
      void loadAdvisorLinks();
    }
  }, [initialTab, isStaffReadOnly, loadAdvisorLinks]);

  const activeMonths = previewMonths ?? draftMonths;

  const diffMap = useMemo(() => {
    if (!previewMonths) return undefined;
    return diffMonthsCells(draftMonths, previewMonths);
  }, [draftMonths, previewMonths]);

  const modifiedCellsCount = useMemo(() => {
    if (!diffMap) return 0;
    let total = 0;
    for (const fields of Object.values(diffMap)) {
      total += Object.values(fields).filter(Boolean).length;
    }
    return total;
  }, [diffMap]);

  const hasValidSalesMonth = useMemo(() => {
    return activeMonths.some((m) => computeMonthKPIs(m).sales > 0);
  }, [activeMonths]);

  const prime = summary.prime_cost_ratio;
  const primeBadge = useMemo(() => {
    if (summary.avg_monthly_sales <= 0) {
      return {
        label: 'Sin datos aún',
        colorClass: 'text-zinc-400 border-white/10 bg-zinc-900/70',
        barColor: 'bg-zinc-600',
        barPct: 0,
      };
    }
    if (prime < 60) {
      return {
        label: 'Óptimo (<60%)',
        colorClass: 'text-[#00FF66] border-[#00FF66]/40 bg-emerald-950/30',
        barColor: 'bg-[#00FF66]',
        barPct: Math.min(100, Math.max(10, prime)),
      };
    }
    if (prime <= 68) {
      return {
        label: 'Vigilancia (60–68%)',
        colorClass: 'text-amber-300 border-amber-500/40 bg-amber-950/30',
        barColor: 'bg-amber-400',
        barPct: Math.min(100, prime),
      };
    }
    return {
      label: 'Crítico (>68%)',
      colorClass: 'text-red-300 border-red-500/60 bg-red-950/40 animate-pulse',
      barColor: 'bg-red-500',
      barPct: Math.min(100, prime),
    };
  }, [prime, summary.avg_monthly_sales]);

  const accountantShareMessage = useMemo(() => {
    if (createdAdvisorUrl) {
      return [
        `Hola, ¿qué tal? Necesito calibrar el cuadro de mando financiero de ${restaurantName} en Simbionte.`,
        '',
        'Puedes introducir los datos agregados de los últimos 3 meses cerrados (o subir nuestra plantilla Excel) directamente desde este enlace seguro de un solo uso (caduca en 72h, sin necesidad de crear cuenta):',
        createdAdvisorUrl,
        '',
        '¡Muchas gracias!',
      ].join('\n');
    }
    return [
      `Hola, ¿qué tal? Necesito calibrar el cuadro de mando financiero de ${restaurantName} en Simbionte.`,
      '',
      'Te adjunto la plantilla Excel oficial ("simbionte_historico_3_meses.xlsx") con los últimos 3 meses cerrados.',
      'Solo necesitamos rellenar las cifras sin IVA de ventas, compras F&B, nóminas brutas + SS empresa, alquiler, suministros y modelos AEAT (303/111/115) si los tienes a mano.',
      '',
      'Cuando me la devuelvas rellena la subo en 10 segundos. ¡Muchas gracias!',
    ].join('\n');
  }, [restaurantName, createdAdvisorUrl]);

  const handleFileSelected = async (file: File | null | undefined) => {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith('.xlsx')) {
      toast.error('Solo se admiten archivos Excel .xlsx (descarga la plantilla oficial).');
      return;
    }
    if (file.size > 2 * 1024 * 1024) {
      toast.error('El archivo supera el límite de 2 MB.');
      return;
    }
    await uploadExcelForPreview(file);
  };

  const handleDrop = async (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDraggingFile(false);
    if (isStaffReadOnly || isImporting) return;
    const file = e.dataTransfer.files?.[0];
    await handleFileSelected(file);
  };

  const handleQuickEstimateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const parsedSales = parseLocaleDecimal(quickSales);
    const staffInt = Number.parseInt(quickStaff, 10);

    if (parsedSales === null || Number.isNaN(parsedSales) || parsedSales <= 0) {
      toast.error('Introduce una facturación mensual aproximada mayor a 0 €.');
      return;
    }
    if (!Number.isInteger(staffInt) || staffInt < 0 || staffInt > 250) {
      toast.error('Introduce un número de empleados válido (0–250).');
      return;
    }

    const ok = await runQuickEstimate({
      avg_monthly_sales: parsedSales,
      staff_count: staffInt,
    });
    if (ok) {
      setQuickModalOpen(false);
    }
  };

  const handleOpenAccountantFlow = async () => {
    setCopiedMsg(false);
    setCopiedLink(false);
    setAccountantModalOpen(true);
    await loadAdvisorLinks();
  };

  const handleCreateAdvisorLink = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsCreatingAdvisorLink(true);
    setCopiedLink(false);
    try {
      const created = await api.createAdvisorBaselineLink(advisorLabel);
      setCreatedAdvisorUrl(created.advisor_url);
      setAdvisorLabel('');
      toast.success('Enlace seguro (72h) generado. Cópialo ahora para enviarlo a tu gestoría.');
      await loadAdvisorLinks();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'No se pudo generar el enlace seguro.');
    } finally {
      setIsCreatingAdvisorLink(false);
    }
  };

  const handleRevokeAdvisorLink = async (linkId: string) => {
    setRevokingLinkId(linkId);
    try {
      await api.revokeAdvisorBaselineLink(linkId);
      setCreatedAdvisorUrl(null);
      toast.success('Enlace revocado correctamente.');
      await loadAdvisorLinks();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'No se pudo revocar el enlace.');
    } finally {
      setRevokingLinkId(null);
    }
  };

  const handleCopyAdvisorLink = async () => {
    if (!createdAdvisorUrl) return;
    try {
      await navigator.clipboard.writeText(createdAdvisorUrl);
      setCopiedLink(true);
      toast.success('Enlace copiado al portapapeles');
    } catch {
      toast.error('No se pudo copiar automáticamente; selecciona el enlace manualmente.');
    }
  };

  const handleCopyAccountantMessage = async () => {
    try {
      await navigator.clipboard.writeText(accountantShareMessage);
      setCopiedMsg(true);
      toast.success('Mensaje copiado al portapapeles');
    } catch {
      toast.error('No se pudo copiar automáticamente; selecciona el texto manualmente.');
    }
  };

  const handleConfirmClick = async () => {
    if (!hasValidSalesMonth) {
      toast.error('Introduce las Ventas Netas (> 0 €) de al menos 1 mes antes de confirmar.');
      return;
    }
    if (cellErrors.length > 0) {
      toast.error('Corrige las celdas marcadas en rojo antes de confirmar.');
      return;
    }
    if (previewMonths) {
      await applyExcelPreview(true);
    } else {
      await confirmBaseline();
    }
  };

  if (isLoading && activeMonths.length === 0) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-32 w-full rounded-2xl" />
        <Skeleton className="h-16 w-full rounded-xl" />
        <Skeleton className="h-[440px] w-full rounded-2xl" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Cabecera + Tacómetro en Vivo de Prime Cost */}
      <div className="rounded-2xl border border-white/10 bg-gradient-to-br from-zinc-950 via-zinc-950 to-emerald-950/20 p-5 md:p-6 space-y-5 shadow-2xl">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-5">
          <div className="space-y-2 max-w-2xl">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-bold uppercase tracking-wider bg-emerald-500/15 text-[#00FF66] border border-[#00FF66]/30">
                <Sparkles className="w-3.5 h-3.5" />
                {isOnboardingMode ? 'Calibración Inicial 3M' : 'Histórico Manual 3 Meses'}
              </span>
              <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-mono bg-zinc-900 text-zinc-300 border border-white/10">
                Anti-HERMES · SELF_DECLARED_BASELINE
              </span>
              {historicalOnboardingStatus === 'COMPLETED' && (
                <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                  <CheckCircle2 className="w-3 h-3" />
                  ACTIVO EN CFO
                </span>
              )}
            </div>

            <h2 className="text-xl md:text-2xl font-bold text-white tracking-tight">
              Carga Histórica (Últimos 3 Meses Cerrados)
            </h2>
            <p className="text-xs md:text-sm text-zinc-400 leading-relaxed">
              Calibra tu Prime Cost real, Break-Even diario y Hucha AEAT en menos de 3 minutos sin
              vincular bancos ni TPV todavía. Si ya conectas tu TPV o facturas OCR después, los datos
              auditados prevalecerán automáticamente.
            </p>
          </div>

          {/* Tacómetro en Vivo de Prime Cost */}
          <div
            className={cn(
              'rounded-2xl border p-4 min-w-[260px] lg:min-w-[300px] space-y-2.5 transition-all',
              primeBadge.colorClass
            )}
          >
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold uppercase tracking-wider flex items-center gap-1.5">
                <Gauge className="w-4 h-4" />
                Tacómetro Prime Cost
              </span>
              <span className="text-[11px] font-bold px-2 py-0.5 rounded-full bg-black/40 border border-current/20">
                {primeBadge.label}
              </span>
            </div>

            <div className="flex items-baseline justify-between gap-4">
              <div className="text-3xl font-extrabold font-mono tracking-tight">
                {summary.avg_monthly_sales > 0 ? `${prime.toFixed(1)}%` : '—'}
              </div>
              <div className="text-right text-[11px] text-zinc-300 font-mono">
                <div>Food: {summary.avg_monthly_sales > 0 ? `${summary.food_cost_ratio.toFixed(1)}%` : '—'}</div>
                <div>Labor: {summary.avg_monthly_sales > 0 ? `${summary.labor_cost_ratio.toFixed(1)}%` : '—'}</div>
              </div>
            </div>

            <div className="h-2 w-full rounded-full bg-black/50 overflow-hidden border border-white/10">
              <div
                className={cn('h-full transition-all duration-300', primeBadge.barColor)}
                style={{ width: `${primeBadge.barPct}%` }}
              />
            </div>

            <div className="flex items-center justify-between text-[11px] text-zinc-300 pt-0.5">
              <span>Break-even: {summary.avg_monthly_sales > 0 ? `${formatEur(summary.break_even_daily)}/d` : '—'}</span>
              <span>Hucha AEAT: {summary.avg_monthly_sales > 0 ? `${formatEur(summary.aeat_weekly_reserve)}/sem` : '—'}</span>
            </div>
          </div>
        </div>

        {/* Read-only notice for STAFF */}
        {isStaffReadOnly && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-950/25 px-4 py-3 flex items-center gap-3 text-xs text-amber-200">
            <ShieldAlert className="w-4 h-4 text-amber-400 shrink-0" />
            <span>
              Tu perfil es <strong>STAFF</strong> (solo lectura). Solo el Propietario o Admin puede editar o confirmar el histórico financiero.
            </span>
          </div>
        )}

        {/* Action Bar: Quick Estimate, Gestor, Excel Template, Import */}
        {!isStaffReadOnly && (
          <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-white/10">
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setQuickModalOpen(true)}
                disabled={isSaving || isImporting}
                className="border-[#00FF66]/40 bg-[#00FF66]/10 hover:bg-[#00FF66]/20 text-[#00FF66] font-semibold h-9"
              >
                <Calculator className="w-4 h-4 mr-1.5" />
                Estimación Rápida (60s)
              </Button>

              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleOpenAccountantFlow}
                disabled={isSaving || isImporting}
                className="border-violet-500/40 bg-violet-500/10 hover:bg-violet-500/20 text-violet-200 font-medium h-9"
              >
                <Send className="w-4 h-4 mr-1.5" />
                Enviar plantilla a mi gestor
              </Button>

              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => void downloadTemplate()}
                disabled={isSaving || isImporting}
                className="border-white/15 bg-zinc-900 hover:bg-zinc-800 text-zinc-200 h-9"
              >
                <Download className="w-4 h-4 mr-1.5" />
                Descargar Plantilla Excel (.xlsx)
              </Button>

              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => fileInputRef.current?.click()}
                disabled={isSaving || isImporting}
                className="border-cyan-500/40 bg-cyan-500/10 hover:bg-cyan-500/20 text-cyan-200 font-medium h-9"
              >
                {isImporting ? (
                  <Loader2 className="w-4 h-4 mr-1.5 animate-spin" />
                ) : (
                  <Upload className="w-4 h-4 mr-1.5" />
                )}
                Importar Excel (.xlsx)
              </Button>
              <input
                ref={fileInputRef}
                type="file"
                accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  void handleFileSelected(file);
                  e.target.value = '';
                }}
              />
            </div>

            {historicalOnboardingStatus === 'COMPLETED' && !isOnboardingMode && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => void recalculate()}
                disabled={isSaving}
                className="text-zinc-300 hover:text-white h-9"
              >
                <RefreshCw className={cn('w-3.5 h-3.5 mr-1.5', isSaving && 'animate-spin')} />
                Recalcular Nudges
              </Button>
            )}
          </div>
        )}
      </div>

      {/* Aha! Moment Card tras Confirmar */}
      {showAhaMoment && (
        <AhaMarginCard
          key={`${summary.prime_cost_ratio}-${summary.avg_monthly_sales}-${summary.confirmed_count}`}
          summary={summary}
          nudgesGenerated={nudgesGenerated}
          onDismiss={dismissAhaMoment}
        />
      )}

      {/* Excel Preview Banner */}
      {previewMonths && (
        <ExcelPreviewBanner
          fileSha256={previewFileSha256}
          modifiedCellsCount={modifiedCellsCount}
          cellErrors={cellErrors}
          warnings={warnings}
          previewMonths={previewMonths}
          isSaving={isSaving}
          onApplyAndConfirm={() => void applyExcelPreview(true)}
          onApplyAsDraft={() => void applyExcelPreview(false)}
          onDiscard={discardExcelPreview}
        />
      )}

      {/* Dropzone compacta .xlsx (cuando no hay preview activo y no es STAFF) */}
      {!isStaffReadOnly && !previewMonths && (
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setIsDraggingFile(true);
          }}
          onDragLeave={() => setIsDraggingFile(false)}
          onDrop={(e) => void handleDrop(e)}
          onClick={() => fileInputRef.current?.click()}
          className={cn(
            'rounded-xl border border-dashed px-4 py-3 flex flex-col sm:flex-row items-center justify-between gap-2 cursor-pointer transition-colors',
            isDraggingFile
              ? 'border-cyan-400 bg-cyan-500/10'
              : 'border-white/15 bg-zinc-950/40 hover:border-white/30 hover:bg-zinc-900/40'
          )}
        >
          <div className="flex items-center gap-2.5 text-xs text-zinc-300">
            <FileSpreadsheet className="w-4 h-4 text-cyan-400 shrink-0" />
            <span>
              ¿Te ha devuelto tu gestor la plantilla rellena?{' '}
              <strong className="text-white">Arrastra tu archivo .xlsx aquí</strong> o haz clic para previsualizarlo antes de guardar.
            </span>
          </div>
          <span className="text-[11px] font-mono text-zinc-500 shrink-0">Máx. 2 MB · .xlsx</span>
        </div>
      )}

      {/* Grid Editable 3 Meses */}
      <BaselineSpreadsheetGrid
        months={activeMonths}
        diffMap={diffMap}
        cellErrors={cellErrors}
        warnings={warnings}
        onCellChange={updateCell}
        readOnly={isStaffReadOnly || isSaving}
      />

      {/* Sticky Bottom Action Bar */}
      {!isStaffReadOnly && (
        <div className="sticky bottom-16 md:bottom-4 z-30 rounded-2xl border border-white/15 bg-[#0a0a0a]/95 backdrop-blur-xl p-4 flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3 shadow-2xl">
          <div className="text-xs text-zinc-400 flex items-center gap-2">
            {isDirty ? (
              <span className="inline-flex items-center gap-1.5 text-amber-300 font-medium">
                <span className="w-2 h-2 rounded-full bg-amber-400 animate-pulse" />
                Cambios pendientes de guardar
              </span>
            ) : (
              <span>
                Media ventas 3M:{' '}
                <strong className="text-white font-mono">
                  {formatEur(summary.avg_monthly_sales)}/mes
                </strong>
              </span>
            )}
          </div>

          <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5">
            {!previewMonths && (
              <Button
                type="button"
                variant="outline"
                onClick={() => void saveDraft()}
                disabled={isSaving || isImporting}
                className="border-white/15 bg-zinc-900 hover:bg-zinc-800 text-zinc-200 h-11 px-5 rounded-xl"
              >
                {isSaving ? (
                  <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                ) : (
                  <Save className="w-4 h-4 mr-2" />
                )}
                Guardar Borrador
              </Button>
            )}

            <Button
              type="button"
              onClick={() => void handleConfirmClick()}
              disabled={isSaving || isImporting || !hasValidSalesMonth || cellErrors.length > 0}
              className="bg-[#00FF66] text-black hover:bg-[#00d957] font-bold h-11 px-6 rounded-xl shadow-lg shadow-emerald-950/50"
            >
              {isSaving ? (
                <Loader2 className="w-4 h-4 mr-2 animate-spin" />
              ) : (
                <CheckCircle2 className="w-4 h-4 mr-2" />
              )}
              Confirmar y Calcular KPIs
            </Button>
          </div>
        </div>
      )}

      {/* Modal Estimación Rápida (60s) */}
      <Dialog
        isOpen={quickModalOpen}
        onClose={() => setQuickModalOpen(false)}
        title="Estimación Rápida (60s)"
      >
        <form onSubmit={(e) => void handleQuickEstimateSubmit(e)} className="space-y-4 pt-2">
          <p className="text-xs text-zinc-400 leading-relaxed">
            Pre-rellenaremos los 3 últimos meses con benchmarks españoles de hostelería para que
            puedas ajustar los importes exactos en segundos.
          </p>

          <div className="space-y-1.5">
            <label className="text-xs font-medium text-zinc-200">
              Facturación media mensual aproximada (sin IVA, €)
            </label>
            <Input
              type="text"
              inputMode="decimal"
              value={quickSales}
              onChange={(e) => setQuickSales(e.target.value)}
              placeholder="Ej: 28000"
              className="bg-zinc-900 border-white/15 font-mono"
              required
            />
          </div>

          <div className="space-y-1.5">
            <label className="text-xs font-medium text-zinc-200">Número de empleados</label>
            <Input
              type="number"
              min={0}
              max={250}
              value={quickStaff}
              onChange={(e) => setQuickStaff(e.target.value)}
              className="bg-zinc-900 border-white/15 font-mono"
              required
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => setQuickModalOpen(false)}
              disabled={isSaving}
            >
              Cancelar
            </Button>
            <Button
              type="submit"
              disabled={isSaving}
              className="bg-[#00FF66] text-black hover:bg-[#00d957] font-bold"
            >
              {isSaving && <Loader2 className="w-4 h-4 mr-2 animate-spin" />}
              Generar Borrador Editable
            </Button>
          </div>
        </form>
      </Dialog>

      {/* Modal Invitar Gestoría (Magic Link 72h + Plantilla Excel) */}
      <Dialog
        isOpen={accountantModalOpen}
        onClose={() => setAccountantModalOpen(false)}
        title="Invitar a tu Gestoría (Magic Link 72h o Excel)"
      >
        <div className="space-y-4 pt-2 max-h-[75vh] overflow-y-auto pr-1">
          {/* Bloque 1: Enlace Mágico Seguro */}
          <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/20 p-3.5 space-y-3">
            <div className="flex items-start justify-between gap-2">
              <div className="space-y-0.5">
                <p className="text-xs font-bold text-[#00FF66] flex items-center gap-1.5">
                  <ShieldCheck className="w-4 h-4" />
                  Enlace Seguro de Un Solo Uso (72h)
                </p>
                <p className="text-[11px] text-zinc-300 leading-relaxed">
                  Tu gestor sube los 3 meses sin crear cuenta y sin ver datos previos ni cuentas bancarias.
                </p>
              </div>
            </div>

            <form onSubmit={(e) => void handleCreateAdvisorLink(e)} className="flex flex-col sm:flex-row gap-2">
              <Input
                type="text"
                maxLength={120}
                value={advisorLabel}
                onChange={(e) => setAdvisorLabel(e.target.value)}
                placeholder="Referencia gestoría (opcional, sin email/DNI)"
                className="bg-zinc-900/90 border-white/15 text-xs h-9"
              />
              <Button
                type="submit"
                size="sm"
                disabled={isCreatingAdvisorLink}
                className="bg-[#00FF66] text-black hover:bg-[#00d957] font-bold h-9 shrink-0"
              >
                {isCreatingAdvisorLink ? (
                  <Loader2 className="w-4 h-4 mr-1.5 animate-spin" />
                ) : (
                  <Link2 className="w-4 h-4 mr-1.5" />
                )}
                Generar Enlace Seguro (72h)
              </Button>
            </form>

            {createdAdvisorUrl && (
              <div className="rounded-lg border border-[#00FF66]/40 bg-black/50 p-2.5 space-y-2">
                <p className="text-[11px] font-semibold text-emerald-300">
                  Enlace generado (se muestra una única vez — cópialo ahora):
                </p>
                <div className="flex items-center gap-2">
                  <input
                    readOnly
                    value={createdAdvisorUrl}
                    className="w-full rounded-md border border-white/10 bg-zinc-900 px-2.5 py-1.5 text-[11px] font-mono text-zinc-100 outline-none"
                  />
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => void handleCopyAdvisorLink()}
                    className="border-emerald-500/40 bg-emerald-500/10 text-emerald-200 h-8 shrink-0"
                  >
                    <Copy className="w-3.5 h-3.5 mr-1" />
                    {copiedLink ? '¡Copiado!' : 'Copiar'}
                  </Button>
                </div>
              </div>
            )}
          </div>

          {/* Mensaje listo para WhatsApp / Email */}
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-medium text-zinc-400">
                Mensaje listo para enviar por WhatsApp o Email:
              </span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => void downloadTemplate()}
                className="h-7 text-[11px] text-cyan-300 hover:text-cyan-200 px-2"
              >
                <Download className="w-3.5 h-3.5 mr-1" />
                Descargar .xlsx
              </Button>
            </div>

            <textarea
              readOnly
              rows={5}
              value={accountantShareMessage}
              className="w-full rounded-xl border border-white/10 bg-zinc-900/90 p-3 text-xs text-zinc-200 leading-relaxed outline-none"
            />

            <div className="flex flex-wrap items-center justify-between gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => void handleCopyAccountantMessage()}
                className="border-white/15 bg-zinc-900 hover:bg-zinc-800 text-white"
              >
                <Copy className="w-4 h-4 mr-1.5" />
                {copiedMsg ? '¡Copiado!' : 'Copiar mensaje'}
              </Button>

              <div className="flex items-center gap-2">
                <a
                  href={`https://wa.me/?text=${encodeURIComponent(accountantShareMessage)}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold transition-colors"
                >
                  <MessageCircle className="w-4 h-4" />
                  WhatsApp
                </a>
                <a
                  href={`mailto:?subject=${encodeURIComponent(
                    `Acceso Seguro 3M — ${restaurantName}`
                  )}&body=${encodeURIComponent(accountantShareMessage)}`}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-xs font-semibold transition-colors"
                >
                  <Mail className="w-4 h-4" />
                  Email
                </a>
              </div>
            </div>
          </div>

          {/* Historial de Enlaces Generados (solo metadatos, sin tokens) */}
          <div className="border-t border-white/10 pt-3 space-y-2">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
              Historial reciente de enlaces
            </p>
            {isLoadingAdvisorLinks ? (
              <p className="text-xs text-zinc-500">Cargando enlaces...</p>
            ) : advisorLinks.length === 0 ? (
              <p className="text-xs text-zinc-500">
                Aún no has generado ningún enlace temporal para gestoría.
              </p>
            ) : (
              <div className="space-y-1.5">
                {advisorLinks.slice(0, 5).map((link) => {
                  const statusBadgeClass =
                    link.status === 'ACTIVE'
                      ? 'bg-emerald-500/15 text-[#00FF66] border-[#00FF66]/30'
                      : link.status === 'SUBMITTED'
                        ? 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30'
                        : 'bg-zinc-800 text-zinc-400 border-white/10';
                  return (
                    <div
                      key={link.id}
                      className="flex items-center justify-between gap-2 rounded-lg border border-white/10 bg-zinc-900/60 px-3 py-2 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="font-medium text-zinc-200 truncate">
                            {link.advisor_label || 'Gestoría externa'}
                          </span>
                          <span
                            className={cn(
                              'px-2 py-0.5 rounded-full text-[10px] font-mono border',
                              statusBadgeClass
                            )}
                          >
                            {link.status}
                          </span>
                        </div>
                        <p className="text-[10px] font-mono text-zinc-500">
                          Caduca: {new Date(link.expires_at).toLocaleDateString('es-ES')}
                        </p>
                      </div>

                      {link.status === 'ACTIVE' && (
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => void handleRevokeAdvisorLink(link.id)}
                          disabled={revokingLinkId === link.id}
                          className="h-7 px-2 text-rose-300 hover:text-rose-200 hover:bg-rose-500/10 text-[11px]"
                        >
                          {revokingLinkId === link.id ? (
                            <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          ) : (
                            <>
                              <Trash2 className="w-3.5 h-3.5 mr-1" />
                              Revocar
                            </>
                          )}
                        </Button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </Dialog>
    </div>
  );
}
