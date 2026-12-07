'use client';

import React, { useMemo, useState } from 'react';
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Info,
  Layers,
  Sparkles,
} from 'lucide-react';
import type { BaselineCellError, BaselineMonth, BaselineWarning } from '@/services/api';
import {
  BASELINE_ROW_DEFINITIONS,
  computeMonthKPIs,
  computeSummaryFromMonths,
  formatEur,
  parseLocaleDecimal,
  SPANISH_MONTH_SHORT,
  type BaselineNumericField,
  type BaselineRowDefinition,
} from '@/features/finance/baseline/baselineUtils';
import { cn } from '@/lib/utils';

interface BaselineSpreadsheetGridProps {
  months: BaselineMonth[];
  diffMap?: Record<string, Record<string, boolean>>;
  cellErrors: BaselineCellError[];
  warnings: BaselineWarning[];
  onCellChange: (periodKey: string, field: BaselineNumericField, rawValue: string) => void;
  readOnly?: boolean;
}

function getPeriodKey(m: BaselineMonth): string {
  return m.period_key || `${m.period_year}-${String(m.period_month).padStart(2, '0')}`;
}

function getPeriodShortLabel(m: BaselineMonth): string {
  return `${SPANISH_MONTH_SHORT[m.period_month] || m.period_month} ${m.period_year}`;
}

function computeRowAverage(months: BaselineMonth[], def: BaselineRowDefinition): string {
  const vals: number[] = [];
  for (const m of months) {
    const raw = m[def.key];
    if (raw === null || raw === undefined || raw === '') continue;
    const parsed = parseLocaleDecimal(raw);
    if (parsed !== null && !Number.isNaN(parsed)) {
      vals.push(parsed);
    }
  }
  if (vals.length === 0) return '—';
  const avg = vals.reduce((a, b) => a + b, 0) / vals.length;
  if (def.unit === 'DAYS') {
    return `${Math.round(avg)} d`;
  }
  return formatEur(avg);
}

function getInputDisplayValue(raw: string | number | null | undefined): string {
  if (raw === null || raw === undefined) return '';
  return String(raw);
}

function validateCellClient(
  raw: string | number | null | undefined,
  def: BaselineRowDefinition
): string | null {
  if (raw === null || raw === undefined || raw === '') return null;
  if (def.unit === 'DAYS') {
    const n = Number(raw);
    if (!Number.isInteger(n) || n < 1 || n > 31) {
      return 'Entre 1 y 31 días';
    }
    return null;
  }
  const parsed = parseLocaleDecimal(raw);
  if (Number.isNaN(parsed)) {
    return 'Formato numérico inválido';
  }
  if (parsed !== null && !def.allowNegative && parsed < 0) {
    return 'No puede ser negativo';
  }
  return null;
}

function primeTextColor(prime: number): string {
  if (prime <= 0) return 'text-zinc-400';
  if (prime < 60) return 'text-[#00FF66]';
  if (prime <= 68) return 'text-amber-400';
  return 'text-red-400';
}

export function BaselineSpreadsheetGrid({
  months,
  diffMap,
  cellErrors,
  warnings,
  onCellChange,
  readOnly = false,
}: BaselineSpreadsheetGridProps) {
  const [showTier2, setShowTier2] = useState(false);
  const [mobileTab, setMobileTab] = useState<string>('M-3');
  const editedCellRef = React.useRef<{ key: string; dirty: boolean } | null>(null);

  const orderedMonths = useMemo(() => {
    return [...months].sort((a, b) =>
      a.period_year !== b.period_year
        ? a.period_year - b.period_year
        : a.period_month - b.period_month
    );
  }, [months]);

  const tier1Rows = useMemo(
    () => BASELINE_ROW_DEFINITIONS.filter((r) => r.tier === 'tier1'),
    []
  );
  const tier2Rows = useMemo(
    () => BASELINE_ROW_DEFINITIONS.filter((r) => r.tier === 'tier2'),
    []
  );

  const tier2PopulatedCount = useMemo(() => {
    let count = 0;
    for (const def of tier2Rows) {
      const hasAny = orderedMonths.some((m) => {
        const parsed = parseLocaleDecimal(m[def.key] ?? null);
        return parsed !== null && !Number.isNaN(parsed) && parsed !== 0;
      });
      if (hasAny) count += 1;
    }
    return count;
  }, [orderedMonths, tier2Rows]);

  const visibleRows = useMemo(
    () => (showTier2 ? [...tier1Rows, ...tier2Rows] : tier1Rows),
    [showTier2, tier1Rows, tier2Rows]
  );

  const monthKpis = useMemo(() => orderedMonths.map(computeMonthKPIs), [orderedMonths]);
  const summary = useMemo(() => computeSummaryFromMonths(orderedMonths), [orderedMonths]);

  const warningsByCell = useMemo(() => {
    const map = new Map<string, BaselineWarning[]>();
    for (const w of warnings) {
      const k = `${w.period}::${w.field}`;
      const list = map.get(k) ?? [];
      list.push(w);
      map.set(k, list);
    }
    return map;
  }, [warnings]);

  const errorsByCell = useMemo(() => {
    const map = new Map<string, BaselineCellError>();
    for (const err of cellErrors) {
      map.set(`${err.period}::${err.field}`, err);
    }
    return map;
  }, [cellErrors]);

  const handleGridKeyDown = (
    e: React.KeyboardEvent<HTMLInputElement>,
    scope: 'desktop' | 'mobile',
    rowIdx: number,
    colIdx: number,
    totalRows: number
  ) => {
    if (e.key === 'Enter' || e.key === 'ArrowDown') {
      e.preventDefault();
      const nextRow = Math.min(totalRows - 1, rowIdx + 1);
      const nextInput = document.querySelector<HTMLInputElement>(
        `input[data-grid-scope="${scope}"][data-grid-row="${nextRow}"][data-grid-col="${colIdx}"]`
      );
      nextInput?.focus();
      nextInput?.select();
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      const prevRow = Math.max(0, rowIdx - 1);
      const prevInput = document.querySelector<HTMLInputElement>(
        `input[data-grid-scope="${scope}"][data-grid-row="${prevRow}"][data-grid-col="${colIdx}"]`
      );
      prevInput?.focus();
      prevInput?.select();
    }
  };

  const handleBlurFormat = (
    periodKey: string,
    def: BaselineRowDefinition,
    raw: string | number | null | undefined
  ) => {
    const cellKey = `${periodKey}::${def.key}`;
    const wasEditedInFocus =
      editedCellRef.current?.key === cellKey && editedCellRef.current.dirty;
    editedCellRef.current = null;

    if (!wasEditedInFocus || readOnly || def.unit === 'DAYS') return;
    if (raw === null || raw === undefined || String(raw).trim() === '') return;
    const parsed = parseLocaleDecimal(raw);
    if (parsed !== null && !Number.isNaN(parsed)) {
      if (!def.allowNegative && parsed < 0) return;
      const formatted = parsed.toFixed(2);
      if (formatted === String(raw)) return;
      onCellChange(periodKey, def.key, formatted);
    }
  };

  const activeMobileMonth = useMemo(() => {
    if (mobileTab === 'AVG') return null;
    const found = orderedMonths.find((m, idx) => (m.slot || `M-${3 - idx}`) === mobileTab);
    return found ?? orderedMonths[0] ?? null;
  }, [mobileTab, orderedMonths]);

  const renderInputCell = (
    m: BaselineMonth,
    def: BaselineRowDefinition,
    scope: 'desktop' | 'mobile',
    rowIdx: number,
    colIdx: number,
    totalRows: number
  ) => {
    const periodKey = getPeriodKey(m);
    const cellKey = `${periodKey}::${def.key}`;
    const rawVal = m[def.key];
    const displayVal = getInputDisplayValue(rawVal);
    const serverErr = errorsByCell.get(`${periodKey}::${def.key}`);
    const clientErr = validateCellClient(rawVal, def);
    const errMsg = serverErr?.message || clientErr;
    const cellWarnings = warningsByCell.get(`${periodKey}::${def.key}`) ?? [];
    const isDiff = Boolean(diffMap?.[periodKey]?.[def.key]);

    return (
      <div className="space-y-1">
        <div className="relative">
          <input
            type="text"
            inputMode={def.unit === 'DAYS' ? 'numeric' : 'decimal'}
            value={displayVal}
            disabled={readOnly}
            placeholder={def.unit === 'DAYS' ? '26' : '0,00'}
            data-grid-scope={scope}
            data-grid-row={rowIdx}
            data-grid-col={colIdx}
            onFocus={() => {
              editedCellRef.current = { key: cellKey, dirty: false };
            }}
            onChange={(e) => {
              editedCellRef.current = { key: cellKey, dirty: true };
              onCellChange(periodKey, def.key, e.target.value);
            }}
            onBlur={() => handleBlurFormat(periodKey, def, rawVal)}
            onKeyDown={(e) => handleGridKeyDown(e, scope, rowIdx, colIdx, totalRows)}
            className={cn(
              'w-full h-9 rounded-lg px-2.5 pr-7 text-right font-mono text-xs md:text-sm transition-colors outline-none border',
              readOnly
                ? 'bg-zinc-900/40 border-white/5 text-zinc-400 cursor-not-allowed'
                : 'bg-black/60 text-white focus:ring-2 focus:ring-emerald-500/40',
              errMsg
                ? 'border-red-500/70 bg-red-950/30 text-red-200'
                : isDiff
                  ? 'border-cyan-400/70 bg-cyan-500/10 text-cyan-100 ring-1 ring-violet-500/30'
                  : cellWarnings.length > 0
                    ? 'border-amber-500/40 bg-amber-950/10'
                    : 'border-white/10 hover:border-white/20 focus:border-emerald-400/60'
            )}
          />
          <span className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-[10px] text-zinc-500 font-mono">
            {def.unit === 'DAYS' ? 'd' : '€'}
          </span>
        </div>

        {errMsg && (
          <p className="text-[10px] text-red-400 leading-tight">{errMsg}</p>
        )}
        {!errMsg && cellWarnings.length > 0 && (
          <p
            className="text-[10px] text-amber-300/90 leading-tight flex items-start gap-1"
            title={cellWarnings[0].message}
          >
            <AlertTriangle className="w-3 h-3 shrink-0 mt-0.5 text-amber-400" />
            <span className="line-clamp-2">{cellWarnings[0].message}</span>
          </p>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-4">
      {/* Toolbar Tier 1 / Tier 2 */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-xl border border-white/10 bg-zinc-950/70 px-4 py-3">
        <div className="flex items-center gap-2.5">
          <Layers className="w-4 h-4 text-[#00FF66]" />
          <div className="text-xs text-zinc-300">
            <span className="font-semibold text-white">Bloque Express (3 min):</span>{' '}
            {tier1Rows.length} partidas esenciales · usa{' '}
            <kbd className="px-1.5 py-0.5 rounded bg-zinc-800 border border-white/10 text-[10px] font-mono">
              Enter
            </kbd>{' '}
            o{' '}
            <kbd className="px-1.5 py-0.5 rounded bg-zinc-800 border border-white/10 text-[10px] font-mono">
              Tab
            </kbd>{' '}
            y decimales ES/EN (<span className="font-mono text-zinc-200">25.000,50</span> o{' '}
            <span className="font-mono text-zinc-200">25000.50</span>).
          </div>
        </div>

        <button
          type="button"
          onClick={() => setShowTier2((prev) => !prev)}
          className="inline-flex items-center justify-center gap-2 px-3 py-1.5 rounded-lg border border-violet-500/30 bg-violet-500/10 hover:bg-violet-500/20 text-xs font-semibold text-violet-200 transition-colors shrink-0"
        >
          {showTier2 ? (
            <ChevronDown className="w-3.5 h-3.5" />
          ) : (
            <ChevronRight className="w-3.5 h-3.5" />
          )}
          <span>Desglose Gestoría / Modelos AEAT (Tier 2)</span>
          {tier2PopulatedCount > 0 && (
            <span className="px-1.5 py-0.5 rounded-full bg-violet-500/30 text-[10px] font-mono text-violet-100">
              {tier2PopulatedCount}
            </span>
          )}
        </button>
      </div>

      {/* DESKTOP MATRIX */}
      <div className="hidden md:block overflow-x-auto rounded-2xl border border-white/10 bg-zinc-950/80 shadow-xl">
        <table className="w-full border-collapse text-left">
          <thead>
            <tr className="border-b border-white/10 bg-zinc-900/80">
              <th className="sticky left-0 z-20 bg-zinc-900/95 backdrop-blur px-4 py-3 text-xs font-bold uppercase tracking-wider text-zinc-400 min-w-[270px]">
                Partida Contable (Sin IVA)
              </th>
              {orderedMonths.map((m, idx) => (
                <th
                  key={getPeriodKey(m)}
                  className="px-3 py-3 text-right min-w-[165px]"
                >
                  <div className="flex flex-col items-end">
                    <span className="text-[10px] font-mono uppercase tracking-wider text-[#00FF66]">
                      {m.slot || `M-${3 - idx}`}
                    </span>
                    <span className="text-xs font-bold text-white">
                      {getPeriodShortLabel(m)}
                    </span>
                    <span
                      className={cn(
                        'text-[10px] px-1.5 py-0.5 rounded mt-0.5 font-mono',
                        m.status === 'CONFIRMED'
                          ? 'bg-emerald-500/15 text-emerald-300'
                          : 'bg-zinc-800 text-zinc-400'
                      )}
                    >
                      {m.status === 'CONFIRMED' ? 'CONFIRMADO' : 'BORRADOR'}
                    </span>
                  </div>
                </th>
              ))}
              <th className="px-4 py-3 text-right min-w-[130px] bg-zinc-900/60 border-l border-white/5">
                <div className="flex flex-col items-end">
                  <span className="text-[10px] font-mono uppercase tracking-wider text-cyan-400">
                    Media 3M
                  </span>
                  <span className="text-xs font-bold text-zinc-200">Promedio</span>
                </div>
              </th>
            </tr>
          </thead>

          <tbody className="divide-y divide-white/5">
            {visibleRows.map((def, rowIdx) => {
              const prevBlock = rowIdx > 0 ? visibleRows[rowIdx - 1].block : null;
              const prevTier = rowIdx > 0 ? visibleRows[rowIdx - 1].tier : null;
              const isNewBlock = def.block !== prevBlock;
              const isEnteringTier2 = def.tier === 'tier2' && prevTier === 'tier1';

              return (
                <React.Fragment key={def.key}>
                  {isEnteringTier2 && (
                    <tr className="bg-violet-950/30 border-y border-violet-500/30">
                      <td
                        colSpan={orderedMonths.length + 2}
                        className="px-4 py-2 text-xs font-bold text-violet-200 flex items-center gap-2"
                      >
                        <Sparkles className="w-3.5 h-3.5 text-violet-400" />
                        Tier 2 — Desglose Gestoría / Modelos AEAT (303, 111, 115, 130/202) y Financiación
                      </td>
                    </tr>
                  )}

                  {isNewBlock && (
                    <tr className="bg-white/[0.02]">
                      <td
                        colSpan={orderedMonths.length + 2}
                        className="px-4 py-1.5 text-[11px] font-bold uppercase tracking-wider text-zinc-400"
                      >
                        {def.block}
                      </td>
                    </tr>
                  )}

                  <tr className="hover:bg-white/[0.02] transition-colors">
                    <td className="sticky left-0 z-10 bg-zinc-950/95 backdrop-blur px-4 py-2.5 border-r border-white/5 align-top">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <p className="text-xs md:text-sm font-medium text-zinc-100">
                            {def.label}
                            {def.requiredForConfirm && (
                              <span className="text-[#00FF66] ml-1" title="Obligatorio para confirmar">
                                *
                              </span>
                            )}
                          </p>
                          {def.hint && (
                            <p className="text-[10px] text-zinc-500 mt-0.5">{def.hint}</p>
                          )}
                        </div>
                        {def.tier === 'tier2' && (
                          <span className="text-[9px] font-mono px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-300 border border-violet-500/20 shrink-0">
                            T2
                          </span>
                        )}
                      </div>
                    </td>

                    {orderedMonths.map((m, colIdx) => (
                      <td key={`${def.key}-${getPeriodKey(m)}`} className="px-3 py-2 align-top">
                        {renderInputCell(m, def, 'desktop', rowIdx, colIdx, visibleRows.length)}
                      </td>
                    ))}

                    <td className="px-4 py-2.5 text-right font-mono text-xs text-zinc-300 bg-zinc-900/30 border-l border-white/5 align-middle">
                      {computeRowAverage(orderedMonths, def)}
                    </td>
                  </tr>
                </React.Fragment>
              );
            })}

            {/* Live KPI Footer Rows */}
            <tr className="bg-emerald-950/20 border-t-2 border-emerald-500/30">
              <td className="sticky left-0 z-10 bg-zinc-950 px-4 py-2.5 text-xs font-bold text-zinc-200 border-r border-white/5">
                Food Cost % (COGS / Ventas)
              </td>
              {monthKpis.map((k, idx) => (
                <td
                  key={`kpi-fc-${idx}`}
                  className="px-3 py-2.5 text-right font-mono text-xs font-semibold text-zinc-200"
                >
                  {k.sales > 0 ? `${k.foodCostRatio.toFixed(1)}%` : '—'}
                </td>
              ))}
              <td className="px-4 py-2.5 text-right font-mono text-xs font-bold text-white bg-zinc-900/50 border-l border-white/5">
                {summary.avg_monthly_sales > 0 ? `${summary.food_cost_ratio.toFixed(1)}%` : '—'}
              </td>
            </tr>

            <tr className="bg-emerald-950/15">
              <td className="sticky left-0 z-10 bg-zinc-950 px-4 py-2.5 text-xs font-bold text-zinc-200 border-r border-white/5">
                Labor Cost % (Personal / Ventas)
              </td>
              {monthKpis.map((k, idx) => (
                <td
                  key={`kpi-lc-${idx}`}
                  className="px-3 py-2.5 text-right font-mono text-xs font-semibold text-zinc-200"
                >
                  {k.sales > 0 ? `${k.laborCostRatio.toFixed(1)}%` : '—'}
                </td>
              ))}
              <td className="px-4 py-2.5 text-right font-mono text-xs font-bold text-white bg-zinc-900/50 border-l border-white/5">
                {summary.avg_monthly_sales > 0 ? `${summary.labor_cost_ratio.toFixed(1)}%` : '—'}
              </td>
            </tr>

            <tr className="bg-emerald-950/25">
              <td className="sticky left-0 z-10 bg-zinc-950 px-4 py-3 text-xs font-extrabold text-white border-r border-white/5">
                Prime Cost % (Food + Personal)
              </td>
              {monthKpis.map((k, idx) => (
                <td
                  key={`kpi-pc-${idx}`}
                  className={cn(
                    'px-3 py-3 text-right font-mono text-sm font-extrabold',
                    k.sales > 0 ? primeTextColor(k.primeCostRatio) : 'text-zinc-500'
                  )}
                >
                  {k.sales > 0 ? `${k.primeCostRatio.toFixed(1)}%` : '—'}
                </td>
              ))}
              <td
                className={cn(
                  'px-4 py-3 text-right font-mono text-sm font-extrabold bg-zinc-900/60 border-l border-white/5',
                  summary.avg_monthly_sales > 0
                    ? primeTextColor(summary.prime_cost_ratio)
                    : 'text-zinc-500'
                )}
              >
                {summary.avg_monthly_sales > 0 ? `${summary.prime_cost_ratio.toFixed(1)}%` : '—'}
              </td>
            </tr>

            <tr className="bg-zinc-900/40">
              <td className="sticky left-0 z-10 bg-zinc-950 px-4 py-2.5 text-xs font-semibold text-zinc-300 border-r border-white/5">
                Margen Bruto % · Break-Even Diario
              </td>
              {monthKpis.map((k, idx) => (
                <td key={`kpi-be-${idx}`} className="px-3 py-2.5 text-right font-mono text-[11px] text-zinc-300">
                  {k.sales > 0 ? (
                    <span>
                      {k.grossMarginPct.toFixed(1)}% ·{' '}
                      <span className="text-cyan-300">{formatEur(k.breakEvenDaily)}/d</span>
                    </span>
                  ) : (
                    '—'
                  )}
                </td>
              ))}
              <td className="px-4 py-2.5 text-right font-mono text-[11px] font-bold text-cyan-300 bg-zinc-900/60 border-l border-white/5">
                {summary.avg_monthly_sales > 0
                  ? `${summary.gross_margin_pct.toFixed(1)}% · ${formatEur(summary.break_even_daily)}/d`
                  : '—'}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      {/* MOBILE PWA TABS */}
      <div className="md:hidden space-y-3">
        <div className="grid grid-cols-4 gap-1.5 p-1 rounded-xl bg-zinc-900 border border-white/10">
          {orderedMonths.map((m, idx) => {
            const tabId = m.slot || `M-${3 - idx}`;
            const active = mobileTab === tabId;
            return (
              <button
                key={getPeriodKey(m)}
                type="button"
                onClick={() => setMobileTab(tabId)}
                className={cn(
                  'py-2 px-1 rounded-lg text-center transition-colors',
                  active
                    ? 'bg-[#00FF66] text-black font-bold'
                    : 'text-zinc-400 hover:text-white'
                )}
              >
                <div className="text-[10px] font-mono uppercase">{tabId}</div>
                <div className="text-[11px] truncate">{getPeriodShortLabel(m)}</div>
              </button>
            );
          })}
          <button
            type="button"
            onClick={() => setMobileTab('AVG')}
            className={cn(
              'py-2 px-1 rounded-lg text-center transition-colors',
              mobileTab === 'AVG'
                ? 'bg-cyan-400 text-black font-bold'
                : 'text-zinc-400 hover:text-white'
            )}
          >
            <div className="text-[10px] font-mono uppercase">3M</div>
            <div className="text-[11px]">Media</div>
          </button>
        </div>

        {mobileTab === 'AVG' ? (
          <div className="rounded-2xl border border-white/10 bg-zinc-950/80 p-4 space-y-3">
            <h4 className="text-xs font-bold uppercase tracking-wider text-cyan-300">
              Promedio 3 Meses y KPIs
            </h4>
            <div className="divide-y divide-white/5">
              {visibleRows.map((def) => (
                <div key={`m-avg-${def.key}`} className="py-2 flex items-center justify-between gap-3">
                  <span className="text-xs text-zinc-300">{def.label}</span>
                  <span className="text-xs font-mono font-semibold text-white">
                    {computeRowAverage(orderedMonths, def)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        ) : (
          activeMobileMonth && (
            <div className="rounded-2xl border border-white/10 bg-zinc-950/80 p-3.5 space-y-3">
              {visibleRows.map((def, rowIdx) => {
                const prevBlock = rowIdx > 0 ? visibleRows[rowIdx - 1].block : null;
                const isNewBlock = def.block !== prevBlock;
                return (
                  <div key={`mob-${def.key}`} className="space-y-2">
                    {isNewBlock && (
                      <div className="pt-2 pb-1 border-b border-white/10 text-[11px] font-bold uppercase tracking-wider text-[#00FF66]">
                        {def.block}
                      </div>
                    )}
                    <div className="space-y-1">
                      <label className="text-xs font-medium text-zinc-200 flex items-center justify-between">
                        <span>
                          {def.label}
                          {def.requiredForConfirm && <span className="text-[#00FF66] ml-1">*</span>}
                        </span>
                        {def.tier === 'tier2' && (
                          <span className="text-[9px] font-mono px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-300">
                            Tier 2
                          </span>
                        )}
                      </label>
                      {renderInputCell(
                        activeMobileMonth,
                        def,
                        'mobile',
                        rowIdx,
                        0,
                        visibleRows.length
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )
        )}

        {/* Mobile Live KPI strip */}
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/20 p-3.5 grid grid-cols-2 gap-3 text-xs">
          <div>
            <p className="text-[10px] uppercase text-zinc-400">Prime Cost (3M)</p>
            <p className={cn('text-base font-mono font-extrabold', primeTextColor(summary.prime_cost_ratio))}>
              {summary.avg_monthly_sales > 0 ? `${summary.prime_cost_ratio.toFixed(1)}%` : '—'}
            </p>
          </div>
          <div>
            <p className="text-[10px] uppercase text-zinc-400">Break-Even Diario</p>
            <p className="text-base font-mono font-extrabold text-cyan-300">
              {summary.avg_monthly_sales > 0 ? `${formatEur(summary.break_even_daily)}/d` : '—'}
            </p>
          </div>
          <div>
            <p className="text-[10px] uppercase text-zinc-400">Food Cost %</p>
            <p className="font-mono font-semibold text-white">
              {summary.avg_monthly_sales > 0 ? `${summary.food_cost_ratio.toFixed(1)}%` : '—'}
            </p>
          </div>
          <div>
            <p className="text-[10px] uppercase text-zinc-400">Labor Cost %</p>
            <p className="font-mono font-semibold text-white">
              {summary.avg_monthly_sales > 0 ? `${summary.labor_cost_ratio.toFixed(1)}%` : '—'}
            </p>
          </div>
        </div>
      </div>

      {/* Soft warnings footer summary */}
      {warnings.length > 0 && (
        <div className="rounded-xl border border-amber-500/25 bg-amber-950/15 p-3.5 space-y-2">
          <div className="flex items-center gap-2 text-xs font-semibold text-amber-300">
            <Info className="w-4 h-4 shrink-0" />
            <span>
              Avisos preventivos suaves ({warnings.length}) — son orientativos y no bloquean el guardado
            </span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-1.5">
            {warnings.slice(0, 6).map((w, idx) => (
              <div
                key={`grid-warn-${w.code}-${w.period}-${idx}`}
                className="text-[11px] text-amber-200/90 bg-black/30 px-2.5 py-1.5 rounded-lg border border-amber-500/15"
              >
                <span className="font-mono font-bold text-amber-300">{w.period}</span>: {w.message}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
