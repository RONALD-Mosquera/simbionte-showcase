'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useParams } from 'next/navigation';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Download,
  FileSpreadsheet,
  Loader2,
  Lock,
  Send,
  ShieldCheck,
  Upload,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui';
import { SimbionteLogo } from '@/components/SimbionteLogo';
import { BaselineSpreadsheetGrid } from '@/features/finance/components/baseline/BaselineSpreadsheetGrid';
import {
  ALL_BASELINE_ECONOMIC_FIELDS,
  computeClientSoftWarnings,
  computeMonthKPIs,
  diffMonthsCells,
  parseLocaleDecimal,
  type BaselineNumericField,
} from '@/features/finance/baseline/baselineUtils';
import {
  AdvisorApiError,
  type AdvisorPortalSession,
  type BaselineCellError,
  type BaselineMonth,
  type BaselineWarning,
} from '@/services/api';
import { advisorApi } from '@/services/apiGateway';
import { cn } from '@/lib/utils';

export default function AdvisorBaselinePortalPage() {
  const params = useParams<{ token: string }>();
  const token = typeof params?.token === 'string' ? params.token.trim() : '';

  const [session, setSession] = useState<AdvisorPortalSession | null>(null);
  const [months, setMonths] = useState<BaselineMonth[]>([]);
  const [previewMonths, setPreviewMonths] = useState<BaselineMonth[] | null>(null);
  const [previewSha256, setPreviewSha256] = useState<string | null>(null);
  const [cellErrors, setCellErrors] = useState<BaselineCellError[]>([]);
  const [warnings, setWarnings] = useState<BaselineWarning[]>([]);

  const [isLoading, setIsLoading] = useState(true);
  const [isUnavailable, setIsUnavailable] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [conflictError, setConflictError] = useState<string | null>(null);
  const [isImporting, setIsImporting] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submittedAt, setSubmittedAt] = useState<string | null>(null);
  const [isDraggingFile, setIsDraggingFile] = useState(false);

  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const fetchSession = useCallback(async () => {
    if (!token) {
      setIsUnavailable(true);
      setIsLoading(false);
      return;
    }
    setIsLoading(true);
    setLoadError(null);
    setIsUnavailable(false);
    try {
      const data = await advisorApi.getSession(token);
      setSession(data);
      setMonths(data.months);
      setWarnings(computeClientSoftWarnings(data.months));
    } catch (err) {
      if (err instanceof AdvisorApiError && err.status === 410) {
        setIsUnavailable(true);
      } else {
        const msg = err instanceof Error ? err.message : 'No se pudo cargar el enlace de gestoría.';
        setLoadError(msg);
      }
    } finally {
      setIsLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void fetchSession();
  }, [fetchSession]);

  const activeMonths = previewMonths ?? months;

  const diffMap = useMemo(() => {
    if (!previewMonths) return undefined;
    return diffMonthsCells(months, previewMonths);
  }, [months, previewMonths]);

  const modifiedCellsCount = useMemo(() => {
    if (!diffMap) return 0;
    let count = 0;
    for (const fields of Object.values(diffMap)) {
      count += Object.values(fields).filter(Boolean).length;
    }
    return count;
  }, [diffMap]);

  const hasValidSalesMonth = useMemo(() => {
    return activeMonths.some((m) => computeMonthKPIs(m).sales > 0);
  }, [activeMonths]);

  const normalizeCellValueForState = (
    field: BaselineNumericField,
    rawValue: string
  ): string | number | null => {
    if (field === 'opening_days') {
      const cleaned = rawValue.replace(/[^\d]/g, '');
      if (!cleaned) return 26;
      const n = Number.parseInt(cleaned, 10);
      return Number.isFinite(n) ? Math.min(31, Math.max(1, n)) : 26;
    }
    return rawValue === '' ? null : rawValue;
  };

  const buildAdvisorMonthSubmitPayload = (
    month: BaselineMonth
  ): Partial<BaselineMonth> & { period_year: number; period_month: number } => {
    const payload: Partial<BaselineMonth> & { period_year: number; period_month: number } = {
      period_year: month.period_year,
      period_month: month.period_month,
      currency: month.currency || 'EUR',
      opening_days: Number(month.opening_days || 26),
    };

    for (const field of ALL_BASELINE_ECONOMIC_FIELDS) {
      const raw = month[field];
      if (raw === undefined || raw === null || raw === '') {
        payload[field] = null;
        continue;
      }
      const parsed = parseLocaleDecimal(raw);
      if (parsed !== null && !Number.isNaN(parsed)) {
        payload[field] = parsed.toFixed(2);
      } else {
        payload[field] = String(raw);
      }
    }
    return payload;
  };

  const handleCellChange = useCallback(
    (periodKey: string, field: BaselineNumericField, rawValue: string) => {
      const normalizedValue = normalizeCellValueForState(field, rawValue);
      const applyChange = (list: BaselineMonth[]): BaselineMonth[] =>
        list.map((m) => {
          const key = m.period_key || `${m.period_year}-${String(m.period_month).padStart(2, '0')}`;
          if (key !== periodKey) return m;
          return {
            ...m,
            [field]: normalizedValue,
          };
        });

      if (previewMonths) {
        const nextPreview = applyChange(previewMonths);
        setPreviewMonths(nextPreview);
        setWarnings(computeClientSoftWarnings(nextPreview));
      } else {
        const nextMonths = applyChange(months);
        setMonths(nextMonths);
        setWarnings(computeClientSoftWarnings(nextMonths));
      }
      setCellErrors((prev) =>
        prev.filter((err) => !(err.period === periodKey && err.field === field))
      );
      setConflictError(null);
    },
    [months, previewMonths]
  );

  const handleDownloadTemplate = async () => {
    try {
      await advisorApi.downloadTemplate(token);
      toast.success('Plantilla vacía (.xlsx) descargada');
    } catch (err) {
      if (err instanceof AdvisorApiError && err.status === 410) {
        setIsUnavailable(true);
        return;
      }
      toast.error(err instanceof Error ? err.message : 'No se pudo descargar la plantilla');
    }
  };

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

    setIsImporting(true);
    setConflictError(null);
    try {
      const preview = await advisorApi.importExcel(token, file);
      setPreviewMonths(preview.months);
      setPreviewSha256(preview.file_sha256);
      setCellErrors(preview.cell_errors);
      setWarnings(preview.warnings);
      if (preview.has_errors) {
        toast.warning(`Se detectaron ${preview.cell_errors.length} errores en el Excel. Corrígelos antes de enviar.`);
      } else {
        toast.success('Excel validado en preview. Revisa las cifras y pulsa Enviar.');
      }
    } catch (err) {
      if (err instanceof AdvisorApiError && err.status === 410) {
        setIsUnavailable(true);
        return;
      }
      toast.error(err instanceof Error ? err.message : 'Error al procesar el archivo .xlsx');
    } finally {
      setIsImporting(false);
    }
  };

  const handleApplyPreviewToForm = () => {
    if (!previewMonths) return;
    setMonths(previewMonths);
    setPreviewMonths(null);
    setCellErrors([]);
    toast.success('Datos del Excel aplicados al formulario');
  };

  const handleDiscardPreview = () => {
    setPreviewMonths(null);
    setPreviewSha256(null);
    setCellErrors([]);
    setWarnings(computeClientSoftWarnings(months));
  };

  const handleSubmit = async () => {
    if (!hasValidSalesMonth) {
      toast.error('Introduce las Ventas Netas (> 0 €) de al menos 1 mes antes de enviar.');
      return;
    }
    if (cellErrors.length > 0) {
      toast.error('Corrige los errores marcados antes de enviar.');
      return;
    }

    setIsSubmitting(true);
    setConflictError(null);
    try {
      const sourceMonths = previewMonths ?? months;
      const sanitizedMonths = sourceMonths.map(buildAdvisorMonthSubmitPayload);

      const res = await advisorApi.submitBaseline(token, {
        months: sanitizedMonths,
        file_sha256: previewSha256 || undefined,
      });
      setSubmittedAt(res.submitted_at);
      toast.success('Datos enviados correctamente al restaurante');
    } catch (err) {
      if (err instanceof AdvisorApiError) {
        if (err.status === 410) {
          setIsUnavailable(true);
          return;
        }
        if (err.status === 409) {
          setConflictError(err.message);
          toast.error('Conflicto: ya existen meses confirmados por el propietario.');
          return;
        }
      }
      toast.error(err instanceof Error ? err.message : 'No se pudo completar el envío');
    } finally {
      setIsSubmitting(false);
    }
  };

  if (isLoading) {
    return (
      <div className="container mx-auto max-w-5xl py-10 px-4 space-y-6">
        <Skeleton className="h-28 w-full rounded-2xl" />
        <Skeleton className="h-16 w-full rounded-xl" />
        <Skeleton className="h-[420px] w-full rounded-2xl" />
      </div>
    );
  }

  if (isUnavailable) {
    return (
      <div className="container mx-auto max-w-xl py-16 px-4">
        <div className="rounded-2xl border border-rose-500/30 bg-zinc-950/90 p-8 text-center space-y-5 shadow-2xl">
          <div className="mx-auto w-14 h-14 rounded-2xl bg-rose-500/10 border border-rose-500/30 flex items-center justify-center">
            <Lock className="w-7 h-7 text-rose-400" />
          </div>
          <div className="space-y-2">
            <p className="text-[11px] font-mono uppercase tracking-widest text-rose-300">
              Acceso Temporal No Disponible
            </p>
            <h1 className="text-2xl font-bold text-white">
              Este enlace ha expirado, fue revocado o ya fue utilizado
            </h1>
            <p className="text-sm text-zinc-400 leading-relaxed">
              Por seguridad y protección de datos (Zero-Data-Leak), los enlaces para gestoría son de
              un solo uso y caducan a las 72 horas. Solicita al propietario del restaurante un nuevo
              enlace desde su panel de Simbionte.
            </p>
          </div>
        </div>
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="container mx-auto max-w-xl py-16 px-4">
        <div className="rounded-2xl border border-amber-500/30 bg-zinc-950/90 p-8 text-center space-y-4">
          <AlertTriangle className="w-10 h-10 text-amber-400 mx-auto" />
          <h1 className="text-xl font-bold text-white">No pudimos validar el enlace</h1>
          <p className="text-sm text-zinc-400">{loadError}</p>
          <Button type="button" variant="outline" onClick={() => void fetchSession()}>
            Reintentar
          </Button>
        </div>
      </div>
    );
  }

  if (submittedAt) {
    return (
      <div className="container mx-auto max-w-xl py-16 px-4">
        <div className="rounded-2xl border border-[#00FF66]/40 bg-gradient-to-br from-zinc-950 via-zinc-950 to-emerald-950/30 p-8 text-center space-y-5 shadow-2xl">
          <div className="mx-auto w-14 h-14 rounded-2xl bg-emerald-500/15 border border-[#00FF66]/40 flex items-center justify-center">
            <CheckCircle2 className="w-8 h-8 text-[#00FF66]" />
          </div>
          <div className="space-y-2">
            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] font-mono uppercase tracking-wider bg-emerald-500/15 text-[#00FF66] border border-[#00FF66]/30">
              <ShieldCheck className="w-3.5 h-3.5" />
              Envío Único Completado
            </span>
            <h1 className="text-2xl font-bold text-white">
              Datos recibidos de forma segura
            </h1>
            <p className="text-sm text-zinc-300 leading-relaxed">
              El balance de los últimos 3 meses para{' '}
              <strong className="text-white">{session?.restaurant_display_name}</strong> ha sido
              registrado en Simbionte. Este enlace temporal ha quedado cerrado automáticamente.
            </p>
            <p className="text-xs font-mono text-zinc-500 pt-2">
              Registro UTC: {new Date(submittedAt).toLocaleString('es-ES')}
            </p>
          </div>
        </div>
      </div>
    );
  }

  const expiresFormatted = session?.expires_at
    ? new Date(session.expires_at).toLocaleString('es-ES', {
        day: '2-digit',
        month: 'short',
        hour: '2-digit',
        minute: '2-digit',
      })
    : '';

  return (
    <div className="container mx-auto max-w-6xl py-6 px-4 space-y-6 pb-28">
      {/* Cabecera Aislada del Portal de Gestoría */}
      <div className="rounded-2xl border border-white/10 bg-gradient-to-br from-zinc-950 via-zinc-950 to-emerald-950/20 p-5 md:p-6 space-y-5 shadow-2xl">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="flex items-start gap-3.5">
            <div className="h-11 w-11 rounded-xl bg-primary/10 border border-primary/25 flex items-center justify-center shrink-0">
              <SimbionteLogo showText={false} className="w-7 h-7" />
            </div>
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-bold uppercase tracking-wider bg-emerald-500/15 text-[#00FF66] border border-[#00FF66]/30">
                  <ShieldCheck className="w-3.5 h-3.5" />
                  Portal Seguro de Gestoría
                </span>
                {session?.advisor_label && (
                  <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-violet-500/15 text-violet-200 border border-violet-500/30">
                    {session.advisor_label}
                  </span>
                )}
                {expiresFormatted && (
                  <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-mono bg-zinc-900 text-zinc-300 border border-white/10">
                    <Clock className="w-3 h-3 text-amber-400" />
                    Caduca: {expiresFormatted}
                  </span>
                )}
              </div>

              <h1 className="text-xl md:text-2xl font-bold text-white tracking-tight">
                Carga Histórica 3M — {session?.restaurant_display_name}
              </h1>
              <p className="text-xs md:text-sm text-zinc-400 leading-relaxed max-w-3xl">
                Introduce los importes agregados mensuales (base sin IVA) de los últimos 3 meses cerrados
                o sube la plantilla Excel oficial.{' '}
                <span className="text-zinc-300 font-medium">
                  Sin datos personales de empleados ni cuentas bancarias (Zero-Data-Leak).
                </span>
              </p>
            </div>
          </div>
        </div>

        {/* Barra de Plantilla / Importación Excel */}
        <div className="flex flex-wrap items-center gap-2.5 pt-3 border-t border-white/10">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void handleDownloadTemplate()}
            disabled={isImporting || isSubmitting}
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
            disabled={isImporting || isSubmitting}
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
      </div>

      {/* Error de Conflicto 409 */}
      {conflictError && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-950/30 p-4 flex items-start gap-3 text-xs text-rose-200">
          <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
          <div className="space-y-1">
            <p className="font-bold text-rose-300">No se puede sobrescribir un mes ya confirmado</p>
            <p>{conflictError}</p>
          </div>
        </div>
      )}

      {/* Preview Editable Excel (si existe) */}
      {previewMonths && (
        <div className="rounded-2xl border border-cyan-500/40 bg-gradient-to-br from-cyan-950/40 via-zinc-950 to-violet-950/30 p-4 md:p-5 space-y-3">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-bold text-white flex items-center gap-2">
                  <FileSpreadsheet className="w-4 h-4 text-cyan-400" />
                  Preview Excel (.xlsx) listo para revisar
                </span>
                <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-cyan-500/15 text-cyan-300 border border-cyan-400/30">
                  {modifiedCellsCount} {modifiedCellsCount === 1 ? 'celda cargada' : 'celdas cargadas'}
                </span>
                {previewSha256 && (
                  <span className="px-2 py-0.5 rounded-full text-[11px] font-mono bg-emerald-500/10 text-emerald-300 border border-emerald-500/20">
                    SHA-256: {previewSha256.slice(0, 10)}…
                  </span>
                )}
              </div>
              <p className="text-xs text-zinc-300">
                Verifica los importes en la tabla inferior antes de pulsar &ldquo;Enviar Datos al Restaurante&rdquo;.
              </p>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleDiscardPreview}
                disabled={isSubmitting}
                className="border-white/10 bg-zinc-900/80 text-zinc-300 h-9"
              >
                <X className="w-4 h-4 mr-1.5" />
                Descartar
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleApplyPreviewToForm}
                disabled={isSubmitting || cellErrors.length > 0}
                className="border-cyan-500/40 bg-cyan-500/15 text-cyan-200 h-9"
              >
                Fijar en formulario
              </Button>
            </div>
          </div>

          {cellErrors.length > 0 && (
            <div className="rounded-xl border border-red-500/40 bg-red-950/30 p-3 text-xs text-red-200 space-y-1">
              <p className="font-bold text-red-300">
                Errores detectados en el Excel ({cellErrors.length}):
              </p>
              <ul className="grid grid-cols-1 md:grid-cols-2 gap-1 font-mono">
                {cellErrors.map((err, i) => (
                  <li key={`${err.cell}-${i}`}>
                    {err.cell} ({err.period}): {err.message}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {/* Dropzone compacta .xlsx */}
      {!previewMonths && (
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setIsDraggingFile(true);
          }}
          onDragLeave={() => setIsDraggingFile(false)}
          onDrop={(e) => {
            e.preventDefault();
            setIsDraggingFile(false);
            if (isImporting || isSubmitting) return;
            void handleFileSelected(e.dataTransfer.files?.[0]);
          }}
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
              <strong className="text-white">Arrastra aquí tu archivo .xlsx rellenado</strong> o haz clic
              para importarlo al formulario antes de enviar.
            </span>
          </div>
          <span className="text-[11px] font-mono text-zinc-500 shrink-0">Máx. 2 MB · .xlsx</span>
        </div>
      )}

      {/* Grid Editable Reutilizado */}
      <BaselineSpreadsheetGrid
        months={activeMonths}
        diffMap={diffMap}
        cellErrors={cellErrors}
        warnings={warnings}
        onCellChange={handleCellChange}
        readOnly={isSubmitting}
      />

      {/* Sticky Submit Bar */}
      <div className="sticky bottom-4 z-30 rounded-2xl border border-white/15 bg-[#0a0a0a]/95 backdrop-blur-xl p-4 flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3 shadow-2xl">
        <p className="text-xs text-zinc-400">
          Al enviar, este enlace de un solo uso se cerrará automáticamente y notificará al restaurante.
        </p>

        <Button
          type="button"
          onClick={() => void handleSubmit()}
          disabled={isSubmitting || isImporting || !hasValidSalesMonth || cellErrors.length > 0}
          className="bg-[#00FF66] text-black hover:bg-[#00d957] font-bold h-11 px-6 rounded-xl shadow-lg shadow-emerald-950/50"
        >
          {isSubmitting ? (
            <Loader2 className="w-4 h-4 mr-2 animate-spin" />
          ) : (
            <Send className="w-4 h-4 mr-2" />
          )}
          Enviar Datos al Restaurante
        </Button>
      </div>
    </div>
  );
}
