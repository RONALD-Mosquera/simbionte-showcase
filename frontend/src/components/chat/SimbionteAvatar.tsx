'use client';

import React from 'react';
import { motion } from 'framer-motion';
import { ChatAvatarState } from '@/store/chatStore';

export interface SimbionteAvatarProps {
  size?: 'sm' | 'md' | 'lg' | 'xl';
  state?: ChatAvatarState;
  className?: string;
  showStatusDot?: boolean;
}

export const SimbionteAvatar: React.FC<SimbionteAvatarProps> = ({
  size = 'md',
  state = 'idle',
  className = '',
  showStatusDot = true,
}) => {
  const reactId = React.useId().replace(/[^a-zA-Z0-9]/g, '');
  const synapseGradId = `avatarSynapseGrad_${reactId}`;
  const alertGradId = `alertGrad_${reactId}`;
  const avatarGlowId = `avatarGlow_${reactId}`;

  const sizeMap = {
    sm: 'w-8 h-8',
    md: 'w-11 h-11',
    lg: 'w-16 h-16',
    xl: 'w-24 h-24',
  };

  const dotSizeMap = {
    sm: 'w-2 h-2 bottom-0 right-0',
    md: 'w-2.5 h-2.5 bottom-0 right-0',
    lg: 'w-3.5 h-3.5 bottom-0.5 right-0.5',
    xl: 'w-4 h-4 bottom-1 right-1',
  };

  const getRingGradient = () => {
    switch (state) {
      case 'alert':
        return 'from-rose-500 via-amber-500 to-rose-600';
      case 'thinking':
        return 'from-[#00FF66] via-emerald-400 to-[#7C3AED]';
      case 'streaming':
        return 'from-cyan-400 via-[#00FF66] to-[#7C3AED]';
      case 'idle':
      default:
        return 'from-[#7C3AED] via-purple-600 to-[#00FF66]';
    }
  };

  const getRingAnimation = () => {
    switch (state) {
      case 'thinking':
        return {
          rotate: 360,
          transition: { repeat: Infinity, duration: 2.5, ease: 'linear' as const },
        };
      case 'alert':
        return {
          opacity: [1, 0.4, 1],
          scale: [1, 1.03, 1],
          transition: { repeat: Infinity, duration: 0.8, ease: 'easeInOut' as const },
        };
      case 'streaming':
        return {
          opacity: [0.9, 1, 0.9],
          scale: [1, 1.02, 1],
          transition: { repeat: Infinity, duration: 1.2, ease: 'easeInOut' as const },
        };
      case 'idle':
      default:
        return {
          opacity: [0.8, 1, 0.8],
          scale: [0.98, 1.01, 0.98],
          transition: { repeat: Infinity, duration: 4, ease: 'easeInOut' as const },
        };
    }
  };

  const getStarFillColor = () => {
    switch (state) {
      case 'alert':
        return '#EF4444';
      case 'thinking':
        return '#00FF66';
      case 'streaming':
        return '#22D3EE';
      case 'idle':
      default:
        return '#7C3AED';
    }
  };

  return (
    <div
      className={`relative inline-flex items-center justify-center shrink-0 select-none ${sizeMap[size]} ${className}`}
    >
      {/* Halo ambiental dinámico */}
      <motion.div
        className={`absolute -inset-0.5 rounded-full blur-[3px] bg-gradient-to-tr ${getRingGradient()} opacity-60`}
        animate={getRingAnimation()}
      />

      {/* Anillo Perimetral Reactivo */}
      <motion.div
        className={`absolute inset-0 rounded-full p-[1.5px] bg-gradient-to-tr ${getRingGradient()}`}
        animate={state === 'thinking' ? { rotate: 360 } : undefined}
        transition={state === 'thinking' ? { repeat: Infinity, duration: 3, ease: 'linear' } : undefined}
      />

      {/* Contenedor Interior Oscuro (#09090B) */}
      <div className="relative w-full h-full rounded-full bg-[#09090B] flex items-center justify-center overflow-hidden border border-black/40">
        {/* Isotipo Biomédico Central (El Organismo - La Mente Central) */}
        <svg
          viewBox="0 0 100 100"
          className="w-[82%] h-[82%] select-none pointer-events-none"
          fill="none"
          xmlns="http://www.w3.org/2000/svg"
        >
          <defs>
            <linearGradient id={synapseGradId} x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="#7C3AED" />
              <stop offset="50%" stopColor="#8B5CF6" />
              <stop offset="100%" stopColor="#00FF66" />
            </linearGradient>
            <linearGradient id={alertGradId} x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="#EF4444" />
              <stop offset="100%" stopColor="#F59E0B" />
            </linearGradient>
            <filter id={avatarGlowId} x="-25%" y="-25%" width="150%" height="150%">
              <feGaussianBlur stdDeviation="2.5" result="blur" />
              <feComposite in="SourceGraphic" in2="blur" operator="over" />
            </filter>
          </defs>

          {/* Caja Craneal Biomecánica y Red Órbita */}
          <path
            d="M50 14 C32 14 20 28 20 45 C20 62 34 78 50 86 C66 78 80 62 80 45 C80 28 68 14 50 14 Z"
            stroke={state === 'alert' ? `url(#${alertGradId})` : `url(#${synapseGradId})`}
            strokeWidth="2.2"
            strokeOpacity={state === 'alert' ? '0.7' : '0.45'}
            strokeDasharray={state === 'thinking' ? '4 3' : undefined}
            fill="none"
          />

          {/* Micro-módulos laterales de telemetría */}
          <path
            d="M26 32 L16 38 M26 58 L16 52 M74 32 L84 38 M74 58 L84 52"
            stroke={state === 'alert' ? '#EF4444' : '#7C3AED'}
            strokeWidth="1.8"
            strokeOpacity="0.5"
            strokeLinecap="round"
          />

          {/* Hemisferios Cerebrales / Sinapsis reactiva */}
          <motion.path
            d="M35 36 C32 43 37 51 46 53 M65 36 C68 43 63 51 54 53 M50 22 V60 M38 28 C44 33 48 40 48 46 M62 28 C56 33 52 40 52 46"
            stroke={state === 'alert' ? '#EF4444' : '#00FF66'}
            strokeWidth="2.6"
            strokeLinecap="round"
            filter={`url(#${avatarGlowId})`}
            animate={{
              opacity:
                state === 'thinking'
                  ? [0.35, 1, 0.35]
                  : state === 'streaming'
                  ? [0.6, 1, 0.8, 1, 0.6]
                  : state === 'alert'
                  ? [0.3, 1, 0.3]
                  : [0.75, 0.95, 0.75],
              strokeWidth:
                state === 'thinking'
                  ? [2, 3.4, 2]
                  : state === 'streaming'
                  ? [2.2, 3.2, 2.5]
                  : 2.6,
            }}
            transition={{
              repeat: Infinity,
              duration: state === 'alert' ? 0.7 : state === 'thinking' ? 1 : state === 'streaming' ? 0.9 : 4,
            }}
          />

          {/* Barras de ecualización / ondas sinápticas (streaming) */}
          {state === 'streaming' && (
            <motion.g
              initial={{ opacity: 0 }}
              animate={{ opacity: [0.6, 1, 0.6] }}
              transition={{ repeat: Infinity, duration: 0.6 }}
            >
              <line x1="38" y1="62" x2="38" y2="66" stroke="#00FF66" strokeWidth="2" strokeLinecap="round" />
              <line x1="44" y1="60" x2="44" y2="68" stroke="#22D3EE" strokeWidth="2" strokeLinecap="round" />
              <line x1="50" y1="58" x2="50" y2="70" stroke="#00FF66" strokeWidth="2" strokeLinecap="round" />
              <line x1="56" y1="60" x2="56" y2="68" stroke="#22D3EE" strokeWidth="2" strokeLinecap="round" />
              <line x1="62" y1="62" x2="62" y2="66" stroke="#00FF66" strokeWidth="2" strokeLinecap="round" />
            </motion.g>
          )}

          {/* Isotipo Estrella Simbionte en el Núcleo Torácico */}
          <path
            d="M50 67 L53.5 75.5 L62 78 L53.5 80.5 L50 89 L46.5 80.5 L38 78 L46.5 75.5 Z"
            fill={getStarFillColor()}
            filter={`url(#${avatarGlowId})`}
          />
        </svg>

        {/* Punto de Estado Online / Anti-HERMES */}
        {showStatusDot && (
          <div
            className={`absolute ${dotSizeMap[size]} rounded-full border-2 border-[#09090B] flex items-center justify-center`}
          >
            <span
              className={`w-full h-full rounded-full ${
                state === 'alert'
                  ? 'bg-rose-500 animate-ping'
                  : state === 'thinking'
                  ? 'bg-[#00FF66] animate-pulse'
                  : state === 'streaming'
                  ? 'bg-cyan-400 animate-pulse'
                  : 'bg-[#00FF66]'
              }`}
            />
          </div>
        )}
      </div>
    </div>
  );
};
