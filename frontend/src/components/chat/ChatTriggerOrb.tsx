'use client';

import React from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useChatStore } from '@/store/chatStore';
import { SimbionteAvatar } from './SimbionteAvatar';
import { usePathname } from 'next/navigation';
import { isAdvisorPortalPath, isAuthOrCallbackPath } from '@/lib/authRouting';

export const ChatTriggerOrb: React.FC = () => {
  const pathname = usePathname();
  const { isOpen, openChat, avatarState, hasUnreadCriticalAlert } = useChatStore();

  // No renderizar en pantallas de autenticación, onboarding, callbacks OAuth ni portal gestoría
  if (isAuthOrCallbackPath(pathname) || isAdvisorPortalPath(pathname)) return null;

  // Evitar renderizado mientras el Drawer está activo
  if (isOpen) return null;

  const isAlertMode = hasUnreadCriticalAlert || avatarState === 'alert';

  return (
    <AnimatePresence>
      <motion.button
        type="button"
        onClick={openChat}
        initial={{ scale: 0, opacity: 0, y: 20 }}
        animate={{ scale: 1, opacity: 1, y: 0 }}
        exit={{ scale: 0, opacity: 0, y: 20 }}
        transition={{ type: 'spring', stiffness: 350, damping: 25 }}
        whileHover={{ scale: 1.08 }}
        whileTap={{ scale: 0.92 }}
        className="fixed bottom-20 right-4 z-40 touch-manipulation focus:outline-none select-none group"
        aria-label="Abrir Simbionte Mente Central"
      >
        <div className="relative flex items-center justify-center">
          {/* Anillo de aviso ambiental de pulso (Aversión al riesgo / Anti-HERMES) */}
          <motion.div
            className={`absolute -inset-1.5 rounded-full blur-md transition-colors duration-500 ${
              isAlertMode
                ? 'bg-rose-500/60 animate-pulse'
                : 'bg-[#7C3AED]/40 group-hover:bg-[#7C3AED]/60'
            }`}
            animate={
              isAlertMode
                ? {
                    scale: [1, 1.25, 1],
                    opacity: [0.6, 1, 0.6],
                  }
                : {
                    scale: [1, 1.08, 1],
                    opacity: [0.4, 0.7, 0.4],
                  }
            }
            transition={{
              repeat: Infinity,
              duration: isAlertMode ? 1.2 : 4,
              ease: 'easeInOut',
            }}
          />

          {/* Anillo exterior rotativo si hay alerta */}
          {isAlertMode && (
            <motion.div
              className="absolute -inset-1 rounded-full border-2 border-rose-500/60 border-dashed"
              animate={{ rotate: 360 }}
              transition={{ repeat: Infinity, duration: 8, ease: 'linear' }}
            />
          )}

          {/* Contenedor del Botón (56x56 px exactos) */}
          <div
            className={`relative w-14 h-14 rounded-full bg-[#09090B] border flex items-center justify-center overflow-hidden transition-all duration-300 ${
              isAlertMode
                ? 'border-rose-500 shadow-[0_0_25px_rgba(239,68,68,0.55)]'
                : 'border-white/10 shadow-[0_0_20px_rgba(124,58,237,0.35)] group-hover:border-purple-500/50 group-hover:shadow-[0_0_25px_rgba(124,58,237,0.5)]'
            }`}
          >
            <SimbionteAvatar
              size="md"
              state={isAlertMode ? 'alert' : avatarState}
              showStatusDot={false}
            />
          </div>

          {/* Badge de Alerta Táctica Crítica */}
          <AnimatePresence>
            {isAlertMode && (
              <motion.div
                initial={{ scale: 0, rotate: -45 }}
                animate={{ scale: 1, rotate: 0 }}
                exit={{ scale: 0, rotate: 45 }}
                transition={{ type: 'spring', stiffness: 500, damping: 20 }}
                className="absolute -top-1 -right-1 min-w-[20px] h-5 px-1.5 rounded-full bg-rose-600 border-2 border-[#09090B] text-[11px] font-mono font-black text-white flex items-center justify-center shadow-lg"
              >
                !
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </motion.button>
    </AnimatePresence>
  );
};
