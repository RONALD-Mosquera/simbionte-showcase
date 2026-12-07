'use client';

import React, { useState, useRef, useEffect, useCallback } from 'react';
import { motion, AnimatePresence, PanInfo } from 'framer-motion';
import {
  useChatStore,
  type ChatMessage,
  type MissingDataCta,
} from '@/store/chatStore';
import { api } from '@/services/apiGateway';
import { ChatApiError, isSafeInternalRoute, type CFOChatHistoryTurn } from '@/services/api';
import { SimbionteAvatar } from './SimbionteAvatar';
import { ChatMessageBubble } from './ChatMessageBubble';
import {
  X,
  Send,
  Trash2,
  ShieldCheck,
  Cpu,
} from 'lucide-react';
import { Skeleton } from '@/components/ui';
import { toast } from 'sonner';

function extractMissingDataCta(
  metadata: Record<string, unknown> | undefined
): MissingDataCta | null {
  if (!metadata) return null;
  const raw = metadata.missing_data_cta;
  if (!raw || typeof raw !== 'object') return null;
  const candidate = raw as Record<string, unknown>;
  if (typeof candidate.label === 'string' && typeof candidate.route === 'string') {
    const label = candidate.label.trim();
    const route = candidate.route.trim();
    if (label && isSafeInternalRoute(route)) {
      return { label, route };
    }
  }
  return null;
}

function buildConversationHistory(messages: ChatMessage[]): CFOChatHistoryTurn[] {
  return messages
    .filter((m) => !m.id.startsWith('init-') && !m.id.startsWith('err-'))
    .map((m) => {
      const rawContent = typeof m.text === 'string' && m.text.trim() ? m.text : m.content;
      const content = String(rawContent || '').trim().slice(0, 1500);
      const role: 'user' | 'assistant' =
        m.role === 'user' || m.sender === 'user' ? 'user' : 'assistant';
      return { role, content };
    })
    .filter((turn) => turn.content.length > 0)
    .slice(-6);
}

function resolveResponseSeverity(params: {
  abstained: boolean;
  groundingViolation: boolean;
  actionType?: string | null;
  metadata?: Record<string, unknown>;
}): 'normal' | 'warning' | 'critical' {
  const metaSev = String(params.metadata?.severity || '').toLowerCase();
  if (
    metaSev === 'critical' ||
    params.actionType === 'rbac_restricted'
  ) {
    return 'critical';
  }
  if (
    metaSev === 'warning' ||
    metaSev === 'high' ||
    params.abstained ||
    params.groundingViolation ||
    params.actionType === 'schedule_proposal'
  ) {
    return 'warning';
  }
  return 'normal';
}

export const SimbionteChatDrawer: React.FC = () => {
  const {
    isOpen,
    closeChat,
    avatarState,
    setAvatarState,
    messages,
    addMessage,
    clearHistory,
    isTyping,
    setTyping,
    pendingPrompt,
    consumePendingPrompt,
  } = useChatStore();

  const [inputText, setInputText] = useState('');
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const inFlightRef = useRef(false);

  const scrollToBottom = (smooth = true) => {
    messagesEndRef.current?.scrollIntoView({
      behavior: smooth ? 'smooth' : 'auto',
      block: 'end',
    });
  };

  useEffect(() => {
    if (isOpen) {
      scrollToBottom(false);
      const timer = setTimeout(() => {
        inputRef.current?.focus();
      }, 300);
      return () => clearTimeout(timer);
    }
  }, [isOpen]);

  useEffect(() => {
    if (isOpen) {
      scrollToBottom(true);
    }
  }, [messages, isTyping, avatarState, isOpen]);

  const dispatchPrompt = useCallback(
    async (rawQuery: string) => {
      const query = rawQuery.trim().slice(0, 1000);
      if (!query || inFlightRef.current) return;

      inFlightRef.current = true;
      const historyPayload = buildConversationHistory(useChatStore.getState().messages);

      addMessage({
        sender: 'user',
        role: 'user',
        text: query,
        content: query,
        type: 'text',
      });

      setAvatarState('thinking');
      setTyping(true);

      try {
        const res = await api.sendChatMessage({
          message: query,
          history: historyPayload,
        });

        const metadata = res.metadata ?? {};
        const missingCta = extractMissingDataCta(metadata);
        const severity = resolveResponseSeverity({
          abstained: res.abstained,
          groundingViolation: res.grounding_violation,
          actionType: res.action_type,
          metadata,
        });

        const msgType: ChatMessage['type'] =
          res.action_type === 'schedule_proposal'
            ? 'schedule_proposal'
            : res.action_type === 'missing_data_cta' || missingCta
            ? 'missing_data_cta'
            : 'text';

        addMessage({
          sender: 'simbionte',
          role: 'ia',
          text: res.message,
          content: res.message,
          severity,
          type: msgType,
          metadata,
          citations: res.citations,
          data_references: res.data_references,
          abstained: res.abstained,
          is_fiscal_auditable: res.is_fiscal_auditable,
          grounding_violation: res.grounding_violation,
          missing_data_cta: missingCta,
          action_type: res.action_type,
          provider_used: res.provider_used,
          latency_ms: res.latency_ms,
          simulated: res.simulated,
        });

        const shouldAlert =
          severity === 'critical' ||
          severity === 'warning' ||
          res.abstained ||
          res.grounding_violation;
        setAvatarState(shouldAlert ? 'alert' : 'idle');

        if (res.grounding_violation) {
          toast.warning('Una referencia no verificada fue bloqueada por el escudo de grounding.');
        }
      } catch (err) {
        let errorTitle = 'Error de comunicación con la Mente Central';
        let errorContent =
          'No se pudo completar la consulta al CFO IA. Inténtalo de nuevo en unos segundos.';

        if (err instanceof ChatApiError) {
          if (err.status === 429) {
            errorTitle = 'Límite de consultas alcanzado (15/min)';
            errorContent = err.message;
          } else if (err.status === 403) {
            errorTitle = 'Acceso restringido';
            errorContent = err.message;
          } else if (err.status >= 500) {
            errorTitle = 'Motor IA temporalmente no disponible';
            errorContent = err.message;
          } else if (err.message) {
            errorContent = err.message;
          }
        } else if (err instanceof Error && err.message) {
          errorContent = err.message;
        }

        toast.error(errorTitle, { description: errorContent });
        addMessage({
          id: `err-${Date.now()}`,
          sender: 'simbionte',
          role: 'ia',
          text: errorContent,
          content: errorContent,
          severity: 'warning',
          type: 'text',
        });
        setAvatarState('alert');
      } finally {
        setTyping(false);
        inFlightRef.current = false;
      }
    },
    [addMessage, setAvatarState, setTyping]
  );

  useEffect(() => {
    if (isOpen && pendingPrompt && !isTyping && !inFlightRef.current) {
      const consumed = consumePendingPrompt();
      if (consumed?.prompt) {
        void dispatchPrompt(consumed.prompt);
      }
    }
  }, [isOpen, pendingPrompt, isTyping, consumePendingPrompt, dispatchPrompt]);

  const handleDragEnd = (_: MouseEvent | TouchEvent | PointerEvent, info: PanInfo) => {
    if (info.offset.y > 120 || info.velocity.y > 500) {
      closeChat();
    }
  };

  const handleSendMessage = (e: React.FormEvent) => {
    e.preventDefault();
    const query = inputText.trim();
    if (!query || isTyping || inFlightRef.current) return;
    setInputText('');
    void dispatchPrompt(query);
  };

  const handleClearHistory = () => {
    clearHistory();
    toast.info('Terminal táctica purgada. Estado restablecido.');
  };

  return (
    <AnimatePresence>
      {isOpen && (
        <div className="relative z-50">
          {/* Backdrop con desenfoque militar */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            onClick={closeChat}
            className="fixed inset-0 bg-black/80 backdrop-blur-md z-50 touch-none"
            aria-hidden="true"
          />

          {/* Dynamic Bottom Sheet (90dvh adaptativo para teclado móvil) */}
          <motion.div
            initial={{ y: '100%' }}
            animate={{ y: 0 }}
            exit={{ y: '100%' }}
            transition={{ type: 'spring', damping: 30, stiffness: 320 }}
            drag="y"
            dragConstraints={{ top: 0 }}
            dragElastic={0.15}
            onDragEnd={handleDragEnd}
            className="fixed inset-x-0 bottom-0 h-[90dvh] max-h-[90dvh] bg-[#09090B]/95 backdrop-blur-2xl border-t border-white/10 rounded-t-3xl z-50 flex flex-col overflow-hidden shadow-[0_-12px_45px_rgba(0,0,0,0.85)]"
          >
            {/* Drag Handle táctil superior */}
            <div
              className="w-full flex items-center justify-center pt-3 pb-1 cursor-grab active:cursor-grabbing select-none"
              title="Desliza hacia abajo para cerrar"
            >
              <div className="w-12 h-1.5 rounded-full bg-white/20 hover:bg-white/30 transition-colors" />
            </div>

            {/* Cabecera Táctica del Cerebro */}
            <div className="px-4 py-3 flex items-center justify-between border-b border-white/5 bg-white/[0.01]">
              <div className="flex items-center gap-3 min-w-0">
                <SimbionteAvatar size="md" state={avatarState} />
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <h2 className="text-xs md:text-sm font-black tracking-wider text-white uppercase font-mono truncate">
                      SIMBIONTE // MENTE CENTRAL
                    </h2>
                    <span className="flex h-2 w-2 relative shrink-0">
                      <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-[#00FF66] opacity-75" />
                      <span className="relative inline-flex rounded-full h-2 w-2 bg-[#00FF66]" />
                    </span>
                  </div>
                  <p className="text-[10px] md:text-[11px] font-mono text-zinc-400 flex items-center gap-1 truncate">
                    <ShieldCheck className="w-3 h-3 text-[#00FF66] shrink-0" />
                    STATUS: ONLINE · MOTOR DETERMINISTA ZERO-HALLUCINATION
                  </p>
                </div>
              </div>

              {/* Acciones de la cabecera */}
              <div className="flex items-center gap-1.5 shrink-0">
                <button
                  type="button"
                  onClick={handleClearHistory}
                  className="p-2 rounded-xl text-zinc-400 hover:text-white bg-white/[0.03] hover:bg-white/10 border border-white/5 transition-colors"
                  title="Purgar terminal"
                  aria-label="Purgar terminal"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
                <button
                  type="button"
                  onClick={closeChat}
                  className="p-2 rounded-xl text-zinc-400 hover:text-white bg-white/[0.03] hover:bg-white/10 border border-white/5 transition-colors"
                  title="Cerrar terminal"
                  aria-label="Cerrar terminal"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            {/* Feed de Conversación con Scroll Dinámico */}
            <div className="flex-1 overflow-y-auto px-3.5 md:px-5 py-4 space-y-4 font-mono text-sm scrollbar-thin scrollbar-thumb-white/10">
              {messages.map((msg) => (
                <ChatMessageBubble key={msg.id} message={msg} />
              ))}

              {/* Indicador visual de cálculo de la IA */}
              {isTyping && (
                <motion.div
                  initial={{ opacity: 0, y: 5 }}
                  animate={{ opacity: 1, y: 0 }}
                  className="flex items-center gap-2.5 max-w-[85%] text-xs text-zinc-400"
                >
                  <SimbionteAvatar size="sm" state={avatarState} showStatusDot={false} />
                  <div className="flex flex-col gap-2 p-3 rounded-2xl rounded-tl-xs bg-[#09090B] border border-[#00FF66]/30 text-zinc-200 min-w-[240px]">
                    <div className="flex items-center gap-2">
                      <Cpu className="w-3.5 h-3.5 text-[#00FF66] animate-pulse" />
                      <span className="font-mono text-[11px] text-[#00FF66] tracking-wide">
                        CONSULTANDO DATOS VERIFICADOS DEL NEGOCIO...
                      </span>
                    </div>
                    <div className="space-y-1.5 pt-1" aria-hidden="true">
                      <Skeleton className="w-48 h-2.5 rounded bg-[#00FF66]/10" />
                      <Skeleton className="w-36 h-2.5 rounded bg-[#00FF66]/10" />
                    </div>
                  </div>
                </motion.div>
              )}

              <div ref={messagesEndRef} />
            </div>

            {/* Input de Control Táctico Fijado al Pie (Sticky bottom con safe area) */}
            <div className="p-3 md:p-4 border-t border-white/5 bg-[#09090B]/95 sticky bottom-0 z-10 pb-safe">
              <form onSubmit={handleSendMessage} className="flex items-center gap-2">
                <div className="relative flex-1">
                  <input
                    ref={inputRef}
                    type="text"
                    value={inputText}
                    onChange={(e) => setInputText(e.target.value)}
                    placeholder="Pregunta al CFO IA (facturas, TPV, cuadrante, tesorería, AEAT, escandallos)..."
                    disabled={isTyping}
                    maxLength={1000}
                    className="w-full h-11 bg-white/[0.04] border border-white/10 rounded-xl px-3.5 md:px-4 text-xs font-mono text-white placeholder-zinc-500 focus:outline-none focus:border-[#00FF66]/50 focus:ring-1 focus:ring-[#00FF66]/50 disabled:opacity-50 transition-all"
                  />
                </div>

                <button
                  type="submit"
                  disabled={!inputText.trim() || isTyping}
                  className="h-11 px-3.5 md:px-4 rounded-xl bg-gradient-to-r from-[#7C3AED] via-purple-600 to-[#00FF66] text-black font-black font-mono text-xs flex items-center justify-center gap-1.5 disabled:opacity-30 disabled:cursor-not-allowed shadow-[0_0_15px_rgba(0,255,102,0.25)] hover:shadow-[0_0_20px_rgba(0,255,102,0.4)] active:scale-95 transition-all shrink-0"
                  aria-label="Enviar instrucción"
                >
                  <Send className="w-3.5 h-3.5 text-black stroke-[3]" />
                  <span className="hidden sm:inline">EJECUTAR</span>
                </button>
              </form>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
};
