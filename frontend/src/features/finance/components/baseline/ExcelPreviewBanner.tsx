'use client';

import React from 'react';
import { FileSpreadsheet, AlertTriangle, CheckCircle2, X, ShieldCheck } from 'lucide-react';
import { Button } from '@/components/ui/button';
import type { BaselineCellError, BaselineMonth, BaselineWarning } from '@/services/api';

interface ExcelPreviewBannerProps {
  fileSha256: string | null;
  modifiedCellsCount: number;
  cellErrors: BaselineCellError[];
  warnings: BaselineWarning[];
  previewMonths: BaselineMonth[];
  isSaving: boolean;
  onApplyAndConfirm: () => void;
  onApplyAsDraft: () => void;
  onDiscard: () => void;
}

export function ExcelPreviewBanner({
  fileSha256,
  modifiedCellsCount,
  cellErrors,
  warnings,
  previewMonths,
  isSaving,
  onApplyAndConfirm,
  onApplyAsDraft,
  onDiscard,
}: ExcelPreviewBannerProps) {
  const hasErrors = cellErrors.length > 0;

  return (
    <div className="rounded-2xl border border-cyan-500/40 bg-gradient-to-br from-cyan-950/40 via-zinc-950 to-violet-950/30 p-4 md:p-5 space-y-4 shadow-lg shadow-cyan-950/20">
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="flex items-start gap-3">
          <div className="p-2.5 rounded-xl bg-cyan-500/15 border border-cyan-400/30 text-cyan-300 shrink-0">
            <FileSpreadsheet className="w-5 h-5" />
          </div>
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm md:text-base font-bold text-white">
                Preview Editable de Importación Excel (.xlsx)
              </h3>
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-cyan-500/15 text-cyan-300 border border-cyan-400/30">
                {modifiedCellsCount} {modifiedCellsCount === 1 ? 'celda cambiada' : 'celdas cambiadas'}
              </span>
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-mono bg-emerald-500/10 text-emerald-300 border border-emerald-500/20">
                <ShieldCheck className="w-3 h-3" />
                SHA-256: {fileSha256 ? `${fileSha256.slice(0, 10)}…` : 'verificado'}
              </span>
            </div>
            <p className="text-xs text-zinc-300">
              Ningún dato se ha guardado todavía. Las celdas modificadas respecto a tu borrador previo están resaltadas en{' '}
              <span className="text-cyan-300 font-semibold">cyan / violeta</span> y puedes editarlas directamente abajo antes de confirmar.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onDiscard}
            disabled={isSaving}
            className="border-white/10 bg-zinc-900/80 hover:bg-zinc-800 text-zinc-300 h-9"
          >
            <X className="w-4 h-4 mr-1.5" />
            Descartar importación
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onApplyAsDraft}
            disabled={isSaving || hasErrors}
            className="border-violet-500/40 bg-violet-500/10 hover:bg-violet-500/20 text-violet-200 h-9"
          >
            Aplicar como Borrador
          </Button>
          <Button
            type="button"
            size="sm"
            onClick={onApplyAndConfirm}
            disabled={isSaving || hasErrors || previewMonths.length === 0}
            className="bg-[#00FF66] text-black hover:bg-[#00d957] font-bold h-9 px-4"
          >
            <CheckCircle2 className="w-4 h-4 mr-1.5" />
            Aplicar y Confirmar
          </Button>
        </div>
      </div>

      {hasErrors && (
        <div className="rounded-xl border border-red-500/40 bg-red-950/30 p-3 space-y-2">
          <div className="flex items-center gap-2 text-xs font-bold text-red-300">
            <AlertTriangle className="w-4 h-4 text-red-400" />
            Se detectaron {cellErrors.length} errores de validación en celdas (corrígelos en el grid para continuar):
          </div>
          <ul className="grid grid-cols-1 md:grid-cols-2 gap-1.5 text-xs text-red-200/90">
            {cellErrors.map((err, idx) => (
              <li key={`${err.cell}-${idx}`} className="font-mono bg-black/30 px-2.5 py-1 rounded-lg border border-red-500/20">
                <span className="font-bold text-red-300">{err.cell}</span> ({err.period} · {err.field}): {err.message}
              </li>
            ))}
          </ul>
        </div>
      )}

      {warnings.length > 0 && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-950/20 p-3 space-y-1.5">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-amber-300">
            Avisos contables suaves ({warnings.length}) — no bloquean la confirmación
          </p>
          <div className="flex flex-wrap gap-1.5">
            {warnings.slice(0, 6).map((w, idx) => (
              <span
                key={`${w.code}-${w.period}-${idx}`}
                className="text-[11px] px-2.5 py-1 rounded-lg bg-black/40 border border-amber-500/20 text-amber-200"
              >
                <strong className="text-amber-300">{w.period}:</strong> {w.message}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
