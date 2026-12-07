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
import { SimbionteAvatar } from './SimbionteAvatar';
import {
  AlertTriangle,
  AlertOctagon,
  ShieldAlert,
  Zap,
  Activity,
  ArrowRight,
  Sparkles,
  CheckCircle2,
  ExternalLink,
  FileCheck2,
} from 'lucide-react';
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

function formatCitations(rawCitations: ChatCitation[] | undefined): string[] {
  if (!Array.isArray(rawCitations) || rawCitations.length === 0) return [];
  const seen = new Set<string>();
  const labels: string[] = [];

  for (const item of rawCitations) {
    let ref = '';
    if (typeof item === 'string') {
      ref = item.trim();
    } else if (item && typeof item === 'object') {
      const entity = typeof item.entity === 'string' ? item.entity.trim() : '';
      const id = item.id !== undefined && item.id !== null ? String(item.id).trim() : '';
      ref =
        typeof item.ref === 'string' && item.ref.trim()
          ? item.ref.trim()
          : entity && id
          ? `${entity}#${id}`
          : '';
    }
    if (!ref || seen.has(ref)) continue;
    seen.add(ref);
    labels.push(ref.startsWith('[REF:') ? ref : `[REF: ${ref}]`);
  }
  return labels;
}

const SAFE_INTERNAL_ROUTE_RE = /^\/(?!\/|\\)[^\s]*$/;

function isSafeInternalRoute(route: unknown): route is string {
  return (
    typeof route === 'string' &&
    SAFE_INTERNAL_ROUTE_RE.test(route) &&
    !route.includes('://')
  );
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

function ScheduleProposalBubble({
  message,
  citations,
}: {
  message: ChatMessage;
  citations: string[];
}) {
  const [applied, setApplied] = useState(false);
  const meta = message.metadata as ScheduleMetadata | undefined;

  const parsedShiftId =
    meta?.shiftId !== undefined && meta?.shiftId !== null && meta?.shiftId !== ''
      ? Number(meta.shiftId)
      : Number.NaN;
  const isValidShiftId = Number.isInteger(parsedShiftId) && parsedShiftId > 0;

  const handleApply = () => {
    if (!isValidShiftId || applied) return;
    setApplied(true);
    toast.success(`Simulación sandbox: turno #${parsedShiftId} marcado como optimizado`);
  };

  return (
    <div className="bg-zinc-950 border border-[#7C3AED]/40 rounded-xl p-3.5 w-full max-w-[340px] shadow-lg mt-1">
      <div className="mb-2">
        <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">
          SIMULACIÓN DEMO SANDBOX
        </span>
      </div>

      <div className="text-xs text-zinc-300 mb-2.5 leading-relaxed font-mono whitespace-pre-line">
        {typeof message.content === 'string' ? message.content : message.text}
      </div>

      <div className="bg-black/60 border border-white/5 rounded-lg p-2.5 mb-3">
        <div className="flex items-center justify-between gap-2 mb-1.5">
          <p className="text-[10px] font-bold text-zinc-400 uppercase tracking-widest flex items-center gap-1.5 font-mono">
            <Sparkles className="w-3 h-3 text-[#7C3AED]" /> Reajuste de Turno (Demo)
          </p>
          {isValidShiftId && (
            <span className="text-[10px] font-mono text-zinc-400 bg-white/5 px-1.5 py-0.5 rounded">
              Shift#{parsedShiftId}
            </span>
          )}
        </div>
        <div className="text-xs">
          <div className="font-semibold text-white mb-1 font-mono flex items-center justify-between gap-2">
            <span>{meta?.employee || 'Turno demo'}</span>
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
          <span>ID de turno no válido en metadatos. Acción deshabilitada.</span>
        </div>
      )}

      {citations.length > 0 && (
        <div className="flex flex-wrap gap-1.5 mb-3">
          {citations.map((cit) => (
            <span
              key={cit}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-500/10 border border-emerald-500/30 text-[10px] font-mono text-emerald-300"
            >
              <FileCheck2 className="w-2.5 h-2.5" />
              {cit}
            </span>
          ))}
        </div>
      )}

      <button
        type="button"
        onClick={handleApply}
        disabled={!isValidShiftId || applied}
        className={`w-full text-xs font-bold font-mono h-9 transition-all rounded-lg flex items-center justify-center gap-1.5 ${
          applied
            ? 'bg-[#00FF66]/20 text-[#00FF66] border border-[#00FF66]/40 cursor-default'
            : !isValidShiftId
            ? 'bg-zinc-800 text-zinc-500 border border-white/5 cursor-not-allowed'
            : 'bg-gradient-to-r from-[#7C3AED] to-purple-600 hover:from-purple-600 hover:to-purple-500 text-white shadow-[0_0_15px_rgba(124,58,237,0.4)] active:scale-[0.98]'
        }`}
      >
        {applied ? (
          <>
            <CheckCircle2 className="w-3.5 h-3.5 text-[#00FF66]" />
            Turno Reconciliado (Demo)
          </>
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

  const citations = formatCitations(message.citations);
  const missingDataCta = resolveMissingDataCta(message);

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

  const rawText = message.text || (typeof message.content === 'string' ? message.content : '');
  const parsedDirectives = parseClinicalDirectives(rawText);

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
          <div className="flex flex-wrap items-center gap-1.5 mb-2.5">
            <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">
              ENTORNO DEMO SANDBOX
            </span>
          </div>

          {isAlert && (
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
              <span>{isCritical ? 'ALERTA SIMULADA // RIESGO DEMO' : 'AVISO DEMO SANDBOX'}</span>
            </div>
          )}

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

          {citations.length > 0 && (
            <div className="mt-3 pt-2.5 border-t border-white/5 flex flex-wrap gap-1.5">
              {citations.map((cit) => (
                <span
                  key={cit}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-500/10 border border-emerald-500/30 text-[10px] font-mono text-emerald-300"
                >
                  <FileCheck2 className="w-2.5 h-2.5 shrink-0" />
                  {cit}
                </span>
              ))}
            </div>
          )}

          {missingDataCta && (
            <div className="mt-3 pt-2.5 border-t border-white/5">
              <button
                type="button"
                onClick={() => {
                  if (!isSafeInternalRoute(missingDataCta.route)) return;
                  closeChat();
                  router.push(missingDataCta.route);
                }}
                className="inline-flex items-center justify-center gap-2 px-3.5 py-2 rounded-xl bg-gradient-to-r from-[#7C3AED] to-indigo-600 hover:from-purple-500 hover:to-indigo-500 text-white text-xs font-mono font-bold transition-all"
              >
                <span>{missingDataCta.label}</span>
                <ExternalLink className="w-3.5 h-3.5" />
              </button>
            </div>
          )}
        </div>

        <span className="block mt-1 text-[9px] font-mono text-zinc-500 px-1">
          {formatTimestamp(message.timestamp)}
        </span>
      </div>
    </motion.div>
  );
};
