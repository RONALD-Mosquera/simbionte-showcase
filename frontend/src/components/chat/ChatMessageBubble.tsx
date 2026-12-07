'use client';

import React, { useState } from 'react';
import { motion } from 'framer-motion';
import { useRouter } from 'next/navigation';
import {
  useChatStore,
  type ChatCitation,
  type ChatMessage,
  type MissingDataCta,
} from '@/store/chatStore';
import { isSafeInternalRoute } from '@/services/api';
import { SimbionteAvatar } from './SimbionteAvatar';
import {
  AlertTriangle,
  AlertOctagon,
  ShieldAlert,
  ShieldCheck,
  Zap,
  Activity,
  ArrowRight,
  Sparkles,
  CheckCircle2,
  ExternalLink,
  FileCheck2,
  DatabaseZap,
} from 'lucide-react';
import { useEfficiencyStore } from '@/stores/efficiencyStore';
import { toast } from 'sonner';

interface ScheduleMetadata {
  shiftId?: number | string;
  employee?: string;
  original?: string;
  new?: string;
  saving?: string;
  [key: string]: unknown;
}

interface ChatMessageBubbleProps {
  message: ChatMessage;
}

interface ParsedDirective {
  diagnosis?: string;
  risk?: string;
  directive?: string;
  preamble?: string;
}

interface FormattedCitation {
  label: string;
  entity?: string;
}

function parseClinicalDirectives(text: string): ParsedDirective | null {
  if (!text) return null;

  const diagnosisMatch = text.match(
    /\[DIAGN[ÓO]STICO(?:\s+T[ÁA]CTICO)?\]([\s\S]*?)(?=\[(?:RIESGO|DIRECTIVA)|$)/i
  );
  const riskMatch = text.match(
    /\[RIESGO(?:\s+OPERATIVO\s*[\/\-]?\s*FISCAL)?\]([\s\S]*?)(?=\[(?:DIAGN[ÓO]STICO|DIRECTIVA)|$)/i
  );
  const directiveMatch = text.match(
    /\[DIRECTIVA(?:\s+INMEDIATA)?\]([\s\S]*?)(?=\[(?:DIAGN[ÓO]STICO|RIESGO)|$)/i
  );

  if (!diagnosisMatch && !riskMatch && !directiveMatch) {
    return null;
  }

  const firstBracketIndex = text.indexOf('[');
  const preamble = firstBracketIndex > 0 ? text.slice(0, firstBracketIndex).trim() : undefined;

  return {
    preamble,
    diagnosis: diagnosisMatch ? diagnosisMatch[1].trim() : undefined,
    risk: riskMatch ? riskMatch[1].trim() : undefined,
    directive: directiveMatch ? directiveMatch[1].trim() : undefined,
  };
}

function formatCitations(rawCitations: ChatCitation[] | undefined): FormattedCitation[] {
  if (!Array.isArray(rawCitations) || rawCitations.length === 0) return [];
  const seen = new Set<string>();
  const result: FormattedCitation[] = [];

  for (const item of rawCitations) {
    if (typeof item === 'string') {
      const clean = item.trim();
      if (!clean || seen.has(clean)) continue;
      seen.add(clean);
      const label = clean.startsWith('[REF:') ? clean : `[REF: ${clean}]`;
      const entityMatch = clean.match(/^([A-Za-z0-9_]+)#/);
      result.push({ label, entity: entityMatch?.[1] });
    } else if (item && typeof item === 'object') {
      const entity = typeof item.entity === 'string' ? item.entity.trim() : undefined;
      const id = item.id !== undefined && item.id !== null ? String(item.id).trim() : undefined;
      const refStr =
        typeof item.ref === 'string' && item.ref.trim()
          ? item.ref.trim()
          : entity && id
          ? `${entity}#${id}`
          : '';
      if (!refStr || seen.has(refStr)) continue;
      seen.add(refStr);
      result.push({
        label: refStr.startsWith('[REF:') ? refStr : `[REF: ${refStr}]`,
        entity,
      });
    }
  }
  return result;
}

function resolveMissingDataCta(message: ChatMessage): MissingDataCta | null {
  if (
    message.missing_data_cta?.label &&
    isSafeInternalRoute(message.missing_data_cta.route)
  ) {
    return message.missing_data_cta;
  }
  const metaCta = message.metadata?.missing_data_cta;
  if (metaCta && typeof metaCta === 'object') {
    const record = metaCta as Record<string, unknown>;
    if (typeof record.label === 'string' && typeof record.route === 'string') {
      const label = record.label.trim();
      const route = record.route.trim();
      if (label && isSafeInternalRoute(route)) {
        return { label, route };
      }
    }
  }
  return null;
}

function resolveQuickActions(
  message: ChatMessage,
  citations: FormattedCitation[],
  ctaRoute?: string
): Array<{ label: string; route: string }> {
  const actions: Array<{ label: string; route: string }> = [];
  const entities = new Set(citations.map((c) => (c.entity || '').toLowerCase()));
  const metaRoute = isSafeInternalRoute(message.metadata?.route)
    ? message.metadata.route
    : undefined;
  const addUnique = (label: string, route: string) => {
    if (!isSafeInternalRoute(route) || route === ctaRoute) return;
    if (!actions.some((a) => a.route === route)) {
      actions.push({ label, route });
    }
  };

  if (entities.has('invoice') || message.metadata?.invoice_audit) {
    addUnique('Ver Facturas y Ledger', metaRoute ?? '/history');
  }
  if (entities.has('alert') || message.metadata?.fiscal_alert) {
    addUnique('Revisar Escudo Fiscal', metaRoute ?? '/finance');
  }
  if (entities.has('shift') && message.type !== 'schedule_proposal') {
    addUnique('Abrir Cuadrante', metaRoute ?? '/efficiency');
  }
  if (entities.has('recipe') || entities.has('waste') || entities.has('inventory')) {
    addUnique('Ver Escandallos', metaRoute ?? '/costs');
  }
  return actions.slice(0, 2);
}

function ScheduleProposalBubble({
  message,
  citations,
}: {
  message: ChatMessage;
  citations: FormattedCitation[];
}) {
  const [applied, setApplied] = useState(false);
  const [isApplying, setIsApplying] = useState(false);
  const updateShift = useEfficiencyStore((state) => state.updateShift);
  const isMutating = useEfficiencyStore((state) => state.isMutating);
  const meta = message.metadata as ScheduleMetadata | undefined;

  const parsedShiftId =
    meta?.shiftId !== undefined && meta?.shiftId !== null && meta?.shiftId !== ''
      ? Number(meta.shiftId)
      : Number.NaN;
  const isValidShiftId = Number.isInteger(parsedShiftId) && parsedShiftId > 0;

  const handleApply = async () => {
    if (!isValidShiftId || applied || isApplying) return;

    const optimizedHours =
      typeof meta?.new === 'string' && meta.new.trim() ? meta.new.trim() : undefined;
    const saving =
      typeof meta?.saving === 'string' && meta.saving.trim() ? meta.saving.trim() : undefined;

    setIsApplying(true);
    try {
      await updateShift(parsedShiftId, {
        optimizedHours,
        saving,
        status: 'optimized',
      });
      setApplied(true);
      toast.success(`Turno #${parsedShiftId} actualizado en base de datos`);
    } catch (err) {
      toast.error(
        err instanceof Error ? err.message : 'No se pudo aplicar la directiva horaria.'
      );
    } finally {
      setIsApplying(false);
    }
  };

  return (
    <div className="bg-zinc-950 border border-[#7C3AED]/40 rounded-xl p-3.5 w-full max-w-[340px] shadow-lg mt-1">
      <div className="text-xs text-zinc-300 mb-2.5 leading-relaxed font-mono whitespace-pre-line">
        {typeof message.content === 'string' ? message.content : message.text}
      </div>

      <div className="bg-black/60 border border-white/5 rounded-lg p-2.5 mb-3">
        <div className="flex items-center justify-between gap-2 mb-1.5">
          <p className="text-[10px] font-bold text-zinc-400 uppercase tracking-widest flex items-center gap-1.5 font-mono">
            <Sparkles className="w-3 h-3 text-[#7C3AED]" /> Reajuste de Turno
          </p>
          {isValidShiftId && (
            <span className="text-[10px] font-mono text-zinc-400 bg-white/5 px-1.5 py-0.5 rounded">
              Shift#{parsedShiftId}
            </span>
          )}
        </div>
        <div className="text-xs">
          <div className="font-semibold text-white mb-1 font-mono flex items-center justify-between gap-2">
            <span>{meta?.employee || 'Turno verificado'}</span>
            {typeof meta?.saving === 'string' && meta.saving && (
              <span className="text-[11px] text-[#00FF66]">-{meta.saving}</span>
            )}
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-zinc-500 line-through text-[11px] font-mono">
              {meta?.original || 'Horario actual'}
            </span>
            <ArrowRight className="w-3 h-3 text-zinc-500" />
            <span className="text-[#00FF66] font-bold bg-[#00FF66]/10 px-2 py-0.5 rounded text-[11px] font-mono">
              {meta?.new || 'Horario optimizado'}
            </span>
          </div>
        </div>
      </div>

      {!isValidShiftId && (
        <div className="mb-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 px-2.5 py-2 text-[11px] font-mono text-amber-300 flex items-start gap-1.5">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
          <span>
            ID de turno no verificado por el servidor. Acción deshabilitada para proteger tu cuadrante real.
          </span>
        </div>
      )}

      {citations.length > 0 && (
        <div className="flex flex-wrap gap-1.5 mb-3">
          {citations.map((cit) => (
            <span
              key={cit.label}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-500/10 border border-emerald-500/30 text-[10px] font-mono text-emerald-300"
            >
              <FileCheck2 className="w-2.5 h-2.5" />
              {cit.label}
            </span>
          ))}
        </div>
      )}

      <button
        type="button"
        onClick={() => void handleApply()}
        disabled={!isValidShiftId || applied || isApplying || isMutating}
        className={`w-full text-xs font-bold font-mono h-9 transition-all rounded-lg flex items-center justify-center gap-1.5 ${
          applied
            ? 'bg-[#00FF66]/20 text-[#00FF66] border border-[#00FF66]/40 cursor-default'
            : !isValidShiftId
            ? 'bg-zinc-800 text-zinc-500 border border-white/5 cursor-not-allowed'
            : 'bg-gradient-to-r from-[#7C3AED] to-purple-600 hover:from-purple-600 hover:to-purple-500 text-white shadow-[0_0_15px_rgba(124,58,237,0.4)] active:scale-[0.98] disabled:opacity-50'
        }`}
      >
        {applied ? (
          <>
            <CheckCircle2 className="w-3.5 h-3.5 text-[#00FF66]" />
            Turno Reconciliado
          </>
        ) : isApplying ? (
          'Aplicando directiva...'
        ) : (
          'Aceptar Directiva Horaria'
        )}
      </button>
    </div>
  );
}

export const ChatMessageBubble: React.FC<ChatMessageBubbleProps> = ({ message }) => {
  const router = useRouter();
  const closeChat = useChatStore((state) => state.closeChat);

  const isUser = message.sender === 'user' || message.role === 'user';
  const isAlert = message.severity === 'warning' || message.severity === 'critical';
  const isCritical = message.severity === 'critical';

  const formatTimestamp = (ts: string) => {
    try {
      const d = new Date(ts);
      if (Number.isNaN(d.getTime())) return '';
      return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    } catch {
      return '';
    }
  };

  const handleNavigate = (route: string) => {
    if (!isSafeInternalRoute(route)) return;
    closeChat();
    router.push(route);
  };

  // Mensaje de Usuario
  if (isUser) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 8, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.15 }}
        className="flex flex-col items-end max-w-[85%] ml-auto"
      >
        <div className="rounded-2xl rounded-tr-xs px-4 py-3 bg-[#7C3AED]/20 border border-[#7C3AED]/40 text-white text-xs md:text-[13px] leading-relaxed shadow-[0_2px_12px_rgba(124,58,237,0.15)] font-mono">
          <p className="whitespace-pre-line">
            {message.text || (typeof message.content === 'string' ? message.content : '')}
          </p>
        </div>
        <span className="block mt-1 text-[9px] font-mono text-zinc-500 px-1">
          {formatTimestamp(message.timestamp)}
        </span>
      </motion.div>
    );
  }

  const citations = formatCitations(
    message.citations && message.citations.length > 0
      ? message.citations
      : message.data_references
  );
  const missingDataCta = resolveMissingDataCta(message);
  const quickActions = resolveQuickActions(message, citations, missingDataCta?.route);

  // Renderizado especial para propuesta de horario de cuadrante
  if (message.type === 'schedule_proposal') {
    return (
      <div className="flex gap-2.5 justify-start max-w-[95%]">
        <SimbionteAvatar size="sm" state="idle" />
        <div className="flex flex-col">
          <ScheduleProposalBubble message={message} citations={citations} />
          <span className="block mt-1 text-[9px] font-mono text-zinc-500 px-1">
            {formatTimestamp(message.timestamp)}
          </span>
        </div>
      </div>
    );
  }

  // Mensaje de Simbionte // Mente Central
  const rawText = message.text || (typeof message.content === 'string' ? message.content : '');
  const parsedDirectives = parseClinicalDirectives(rawText);

  const showTrustTier =
    typeof message.is_fiscal_auditable === 'boolean' && !message.abstained;

  return (
    <motion.div
      initial={{ opacity: 0, y: 8, scale: 0.98 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      transition={{ duration: 0.18 }}
      className="flex gap-2.5 justify-start max-w-[92%] mr-auto"
    >
      <div className="pt-0.5 shrink-0">
        <SimbionteAvatar
          size="sm"
          state={isCritical || message.severity === 'warning' ? 'alert' : 'idle'}
          showStatusDot={false}
        />
      </div>

      <div className="flex flex-col flex-1 min-w-0">
        <div
          className={`rounded-2xl rounded-tl-xs p-3.5 leading-relaxed text-xs md:text-[13px] transition-colors ${
            isCritical
              ? 'bg-rose-950/30 border border-rose-500/40 text-rose-100 shadow-[0_0_15px_rgba(239,68,68,0.2)]'
              : message.severity === 'warning'
              ? 'bg-amber-950/20 border border-amber-500/30 text-zinc-200 shadow-[0_0_15px_rgba(245,158,11,0.15)]'
              : 'bg-[#09090B] border border-white/10 text-zinc-200'
          }`}
        >
          {/* Cabecera de estado de evidencia / confianza */}
          {(showTrustTier || message.abstained || message.grounding_violation || message.simulated) && (
            <div className="flex flex-wrap items-center gap-1.5 mb-2.5">
              {showTrustTier && (
                <span
                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-mono font-bold border ${
                    message.is_fiscal_auditable
                      ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30'
                      : 'bg-amber-500/10 text-amber-300 border-amber-500/30'
                  }`}
                >
                  <ShieldCheck className="w-2.5 h-2.5" />
                  {message.is_fiscal_auditable ? 'VERIFIED' : 'SELF_DECLARED_BASELINE'}
                </span>
              )}

              {message.abstained && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-amber-500/10 text-amber-300 border border-amber-500/30">
                  <DatabaseZap className="w-2.5 h-2.5" />
                  ABSTENCIÓN DETERMINISTA
                </span>
              )}

              {message.grounding_violation && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-rose-500/15 text-rose-300 border border-rose-500/30">
                  <ShieldAlert className="w-2.5 h-2.5" />
                  CITA BLOQUEADA
                </span>
              )}

              {message.simulated && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">
                  SIMULACIÓN DEMO
                </span>
              )}
            </div>
          )}

          {/* Badge de Advertencia Táctica */}
          {isAlert && !message.abstained && (
            <div
              className={`flex items-center gap-1.5 font-mono text-[11px] font-black tracking-wide uppercase mb-2.5 pb-2 border-b ${
                isCritical
                  ? 'text-rose-400 border-rose-500/30'
                  : 'text-amber-400 border-amber-500/25'
              }`}
            >
              {isCritical ? (
                <AlertOctagon className="w-3.5 h-3.5 text-rose-500 shrink-0 animate-pulse" />
              ) : (
                <AlertTriangle className="w-3.5 h-3.5 text-amber-400 shrink-0" />
              )}
              <span>
                {isCritical
                  ? 'ALERTA CRÍTICA // RESTRICCIÓN O RIESGO'
                  : 'AVISO TÁCTICO // VERIFICAR DATOS'}
              </span>
            </div>
          )}

          {/* Renderizado Estructurado Canónico Clínico */}
          {parsedDirectives ? (
            <div className="space-y-3 font-mono text-[12px] md:text-[13px]">
              {parsedDirectives.preamble && (
                <p className="text-zinc-300 whitespace-pre-line">{parsedDirectives.preamble}</p>
              )}

              {parsedDirectives.diagnosis && (
                <div className="rounded-lg p-2.5 bg-black/40 border-l-2 border-[#00FF66] border-y border-r border-white/5">
                  <div className="flex items-center gap-1.5 text-[#00FF66] font-bold text-[10px] uppercase tracking-wider mb-1">
                    <Activity className="w-3 h-3" />
                    [DIAGNÓSTICO TÁCTICO]
                  </div>
                  <p className="text-zinc-200 whitespace-pre-line leading-relaxed">
                    {parsedDirectives.diagnosis}
                  </p>
                </div>
              )}

              {parsedDirectives.risk && (
                <div className="rounded-lg p-2.5 bg-black/40 border-l-2 border-rose-500 border-y border-r border-white/5">
                  <div className="flex items-center gap-1.5 text-rose-400 font-bold text-[10px] uppercase tracking-wider mb-1">
                    <ShieldAlert className="w-3 h-3" />
                    [RIESGO OPERATIVO / FISCAL]
                  </div>
                  <p className="text-rose-200/90 whitespace-pre-line leading-relaxed">
                    {parsedDirectives.risk}
                  </p>
                </div>
              )}

              {parsedDirectives.directive && (
                <div className="rounded-lg p-2.5 bg-[#7C3AED]/10 border-l-2 border-[#7C3AED] border-y border-r border-[#7C3AED]/20">
                  <div className="flex items-center gap-1.5 text-purple-300 font-bold text-[10px] uppercase tracking-wider mb-1">
                    <Zap className="w-3 h-3 text-[#00FF66]" />
                    [DIRECTIVA INMEDIATA]
                  </div>
                  <p className="text-zinc-100 whitespace-pre-line leading-relaxed font-semibold">
                    {parsedDirectives.directive}
                  </p>
                </div>
              )}
            </div>
          ) : (
            <p className="whitespace-pre-line font-mono text-[12px] md:text-[13px] leading-relaxed">
              {rawText}
            </p>
          )}

          {/* Badges de citación verificada */}
          {citations.length > 0 && (
            <div className="mt-3 pt-2.5 border-t border-white/5 flex flex-wrap gap-1.5">
              {citations.map((cit) => (
                <span
                  key={cit.label}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-500/10 border border-emerald-500/30 text-[10px] font-mono text-emerald-300"
                >
                  <FileCheck2 className="w-2.5 h-2.5 shrink-0" />
                  {cit.label}
                </span>
              ))}
            </div>
          )}

          {/* Botón CTA cuando falta ingesta de datos (abstención determinista) */}
          {(message.abstained || missingDataCta) && missingDataCta && (
            <div className="mt-3 pt-2.5 border-t border-white/5">
              <button
                type="button"
                onClick={() => handleNavigate(missingDataCta.route)}
                className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-3.5 py-2 rounded-xl bg-gradient-to-r from-[#7C3AED] to-indigo-600 hover:from-purple-500 hover:to-indigo-500 text-white text-xs font-mono font-bold shadow-[0_0_15px_rgba(124,58,237,0.35)] transition-all active:scale-[0.98]"
              >
                <span>{missingDataCta.label}</span>
                <ExternalLink className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {/* Acciones rápidas contextuales (auditoría factura / alerta fiscal / cuadrante / escandallos) */}
          {quickActions.length > 0 && (
            <div className="mt-2.5 flex flex-wrap gap-2">
              {quickActions.map((act) => (
                <button
                  key={act.route}
                  type="button"
                  onClick={() => handleNavigate(act.route)}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-white/[0.04] hover:bg-white/10 border border-white/10 text-[11px] font-mono text-zinc-200 transition-colors"
                >
                  <span>{act.label}</span>
                  <ArrowRight className="w-3 h-3 text-[#00FF66]" />
                </button>
              ))}
            </div>
          )}
        </div>

        <span className="block mt-1 text-[9px] font-mono text-zinc-500 px-1">
          {formatTimestamp(message.timestamp)}
          {typeof message.latency_ms === 'number' && message.latency_ms > 0
            ? ` · ${message.latency_ms}ms`
            : ''}
        </span>
      </div>
    </motion.div>
  );
};
