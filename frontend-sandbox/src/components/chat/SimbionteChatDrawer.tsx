'use client';

import React, { useState, useRef, useEffect, useCallback } from 'react';
import { motion, AnimatePresence, PanInfo } from 'framer-motion';
import { useChatStore, type AddMessageInput } from '@/store/chatStore';
import { SimbionteAvatar } from './SimbionteAvatar';
import { ChatMessageBubble } from './ChatMessageBubble';
import { FOOD_COST_METRIC, MENU_ITEMS } from '@/features/costs/data';
import { STAFF_METRICS } from '@/features/efficiency/data';
import { FISCAL_HEALTH_SCORE, RISKY_CASH_MOVEMENTS } from '@/features/finance/data';
import { MOCK_ALERTS } from '@/features/alerts/data';
import { X, Send, Trash2, ShieldCheck, Cpu } from 'lucide-react';
import { toast } from 'sonner';

function buildSandboxDemoResponse(query: string): AddMessageInput {
  const q = query.toLowerCase();

  if (q.includes('turno') || q.includes('horario') || q.includes('cuadrante') || q.includes('personal')) {
    const overstaffedSlots = STAFF_METRICS.filter((s) => s.status === 'overstaffed');
    const slotList = overstaffedSlots.map((s) => s.hour).join(', ') || '16:00 - 18:00';
    return {
      text: `[DIAGNÓSTICO TÁCTICO]
[Demo Sandbox] Franjas con exceso de personal detectadas en los datos de muestra (${slotList}): 3-4 efectivos para ventas de 50-100€/h.

[RIESGO OPERATIVO / FISCAL]
Desviación simulada del coste de personal por encima del 32% recomendado.

[DIRECTIVA INMEDIATA]
En el entorno demo puedes aceptar este reajuste de turno simulado para probar la interfaz interactiva.`,
      type: 'schedule_proposal',
      severity: 'warning',
      citations: ['DemoShift#101'],
      metadata: {
        shiftId: 101,
        employee: 'Sala Tarde (Demo)',
        original: '15:00 - 18:00',
        new: '15:00 - 16:30',
        saving: '18.00€',
        missing_data_cta: { label: 'Ver Cuadrante Demo', route: '/efficiency' },
      },
      simulated: true,
    };
  }

  if (q.includes('food cost') || q.includes('escandallo') || q.includes('merma') || q.includes('plato')) {
    const puzzleItem = MENU_ITEMS.find((m) => m.category === 'puzzle') ?? MENU_ITEMS[0];
    return {
      text: `[DIAGNÓSTICO TÁCTICO]
[Demo Sandbox] Food Cost Global simulado en ${FOOD_COST_METRIC.value}% (objetivo: ${FOOD_COST_METRIC.target}%, tendencia +${FOOD_COST_METRIC.trend}%). Plato destacado de margen alto y baja rotación: ${puzzleItem.name} (margen ${puzzleItem.margin.toFixed(2)}€).

[RIESGO OPERATIVO / FISCAL]
Desviación de +2.5 puntos porcentuales sobre el objetivo de rentabilidad en carta de prueba.

[DIRECTIVA INMEDIATA]
Revisa la matriz de escandallos y el registro de mermas en el módulo de Costes del sandbox.`,
      severity: 'warning',
      citations: [`DemoRecipe#${puzzleItem.id}`],
      missing_data_cta: { label: 'Abrir Costes y Escandallos Demo', route: '/costs' },
      simulated: true,
    };
  }

  if (q.includes('tesorer') || q.includes('banco') || q.includes('fiscal') || q.includes('iva') || q.includes('caja')) {
    const highRisk = RISKY_CASH_MOVEMENTS[0];
    return {
      text: `[DIAGNÓSTICO TÁCTICO]
[Demo Sandbox] Puntuación de salud fiscal simulada: ${FISCAL_HEALTH_SCORE}/100. Movimiento de riesgo de ejemplo: "${highRisk.description}" (${highRisk.amount}€, ${highRisk.date}).

[RIESGO OPERATIVO / FISCAL]
Pagos sin factura conciliada reducen la trazabilidad ante inspecciones AEAT.

[DIRECTIVA INMEDIATA]
Explora el módulo de Finanzas del sandbox o crea tu cuenta real para conectar tu banco por Open Banking PSD2.`,
      severity: 'critical',
      citations: [`DemoRisk#${highRisk.id}`],
      missing_data_cta: { label: 'Ir a Finanzas Demo', route: '/finance' },
      simulated: true,
    };
  }

  const topAlert = MOCK_ALERTS[0];
  return {
    text: `[DIAGNÓSTICO TÁCTICO]
[Demo Sandbox] Consulta recibida: "${query.slice(0, 60)}". En el entorno /demo se muestran métricas ficticias de prueba (Salud fiscal: ${FISCAL_HEALTH_SCORE}/100, Food Cost: ${FOOD_COST_METRIC.value}%, alerta principal: "${topAlert.title}").

[DIRECTIVA INMEDIATA]
Activa tu espacio real desde /upgrade para consultar tus facturas OCR, ventas TPV, bancos y cuadrantes reales con el motor Zero-Hallucination.`,
    severity: 'normal',
    citations: [`DemoAlert#${topAlert.id}`],
    missing_data_cta: { label: 'Explorar Alertas Demo', route: '/alerts' },
    simulated: true,
  };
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
  const replyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const scrollToBottom = (smooth = true) => {
    messagesEndRef.current?.scrollIntoView({
      behavior: smooth ? 'smooth' : 'auto',
      block: 'end',
    });
  };

  useEffect(() => {
    return () => {
      if (replyTimerRef.current) clearTimeout(replyTimerRef.current);
    };
  }, []);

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

  const dispatchSandboxPrompt = useCallback(
    (rawQuery: string) => {
      const query = rawQuery.trim();
      if (!query || isTyping) return;

      addMessage({
        sender: 'user',
        role: 'user',
        text: query,
        content: query,
        type: 'text',
      });

      setAvatarState('thinking');
      setTyping(true);

      replyTimerRef.current = setTimeout(() => {
        const reply = buildSandboxDemoResponse(query);
        addMessage(reply);
        setAvatarState(
          reply.severity === 'critical' || reply.severity === 'warning' ? 'alert' : 'idle'
        );
        setTyping(false);
      }, 400);
    },
    [addMessage, isTyping, setAvatarState, setTyping]
  );

  useEffect(() => {
    if (isOpen && pendingPrompt && !isTyping) {
      const consumed = consumePendingPrompt();
      if (consumed?.prompt) {
        dispatchSandboxPrompt(consumed.prompt);
      }
    }
  }, [isOpen, pendingPrompt, isTyping, consumePendingPrompt, dispatchSandboxPrompt]);

  const handleDragEnd = (_: MouseEvent | TouchEvent | PointerEvent, info: PanInfo) => {
    if (info.offset.y > 120 || info.velocity.y > 500) {
      closeChat();
    }
  };

  const handleSendMessage = (e: React.FormEvent) => {
    e.preventDefault();
    const query = inputText.trim();
    if (!query || isTyping) return;
    setInputText('');
    dispatchSandboxPrompt(query);
  };

  const handleClearHistory = () => {
    clearHistory();
    toast.info('Terminal demo sandbox purgada.');
  };

  return (
    <AnimatePresence>
      {isOpen && (
        <div className="relative z-50">
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            onClick={closeChat}
            className="fixed inset-0 bg-black/80 backdrop-blur-md z-50 touch-none"
            aria-hidden="true"
          />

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
            <div
              className="w-full flex items-center justify-center pt-3 pb-1 cursor-grab active:cursor-grabbing select-none"
              title="Desliza hacia abajo para cerrar"
            >
              <div className="w-12 h-1.5 rounded-full bg-white/20 hover:bg-white/30 transition-colors" />
            </div>

            <div className="px-4 py-3 flex items-center justify-between border-b border-white/5 bg-white/[0.01]">
              <div className="flex items-center gap-3 min-w-0">
                <SimbionteAvatar size="md" state={avatarState} />
                <div className="min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <h2 className="text-xs md:text-sm font-black tracking-wider text-white uppercase font-mono truncate">
                      SIMBIONTE // CFO IA
                    </h2>
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-indigo-500/20 text-indigo-300 border border-indigo-500/30">
                      MODO SIMULACIÓN SANDBOX (/demo)
                    </span>
                  </div>
                  <p className="text-[10px] md:text-[11px] font-mono text-zinc-400 flex items-center gap-1 truncate mt-0.5">
                    <ShieldCheck className="w-3 h-3 text-[#00FF66] shrink-0" />
                    DATOS SIMULADOS DE DEMOSTRACIÓN · SIN CONEXIÓN A PRODUCCIÓN
                  </p>
                </div>
              </div>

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

            <div className="flex-1 overflow-y-auto px-3.5 md:px-5 py-4 space-y-4 font-mono text-sm">
              {messages.map((msg) => (
                <ChatMessageBubble key={msg.id} message={msg} />
              ))}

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
                        ANALIZANDO DATOS DEMO SANDBOX...
                      </span>
                    </div>
                    <div className="space-y-1.5 pt-1" aria-hidden="true">
                      <div className="w-48 h-2.5 rounded bg-[#00FF66]/10 animate-pulse" />
                      <div className="w-36 h-2.5 rounded bg-[#00FF66]/10 animate-pulse" />
                    </div>
                  </div>
                </motion.div>
              )}

              <div ref={messagesEndRef} />
            </div>

            <div className="p-3 md:p-4 border-t border-white/5 bg-[#09090B]/95 sticky bottom-0 z-10 pb-safe">
              <form onSubmit={handleSendMessage} className="flex items-center gap-2">
                <div className="relative flex-1">
                  <input
                    ref={inputRef}
                    type="text"
                    value={inputText}
                    onChange={(e) => setInputText(e.target.value)}
                    placeholder="Pregunta al CFO IA Demo (ej: revisar turnos, food cost, tesorería)..."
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
                  <span className="hidden sm:inline">PROBAR</span>
                </button>
              </form>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
};
