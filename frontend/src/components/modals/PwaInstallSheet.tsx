'use client';

import React from 'react';
import { Button } from '@/components/ui/button';
import { Download, ShieldCheck, X } from 'lucide-react';

interface PwaInstallSheetProps {
  isVisible: boolean;
  onInstall: () => void;
  onClose: () => void;
}

export function PwaInstallSheet({ isVisible, onInstall, onClose }: PwaInstallSheetProps) {
  if (!isVisible) return null;

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center p-4 bg-black/75 backdrop-blur-md animate-in fade-in duration-300">
      
      {/* Clickeable backdrop para cerrar */}
      <div className="absolute inset-0" onClick={onClose}></div>

      <div className="w-full max-w-sm bg-[#09090B]/95 backdrop-blur-xl border border-white/10 rounded-3xl shadow-[0_20px_60px_rgba(0,0,0,0.85)] relative overflow-hidden animate-in zoom-in-95 duration-300 p-6 text-center">
        
        <div className="absolute -top-20 left-1/2 -translate-x-1/2 w-56 h-36 bg-gradient-to-b from-[#00FF66]/15 via-[#7C3AED]/10 to-transparent blur-2xl pointer-events-none" />

        <button 
          onClick={onClose}
          aria-label="Cerrar"
          className="absolute top-4 right-4 p-2 rounded-full bg-white/5 hover:bg-white/10 text-zinc-400 hover:text-white transition-colors z-10"
        >
          <X size={20} />
        </button>

        <div className="relative z-10 flex flex-col items-center text-center mt-1 mb-5">
          <div className="w-16 h-16 rounded-2xl bg-gradient-to-br from-[#00FF66]/20 via-emerald-500/10 to-[#7C3AED]/20 border border-[#00FF66]/30 shadow-[0_0_25px_rgba(0,255,102,0.15)] flex items-center justify-center mb-4">
            <Download className="w-7 h-7 text-[#00FF66]" />
          </div>
          <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-[#00FF66]/10 border border-[#00FF66]/20 text-[#00FF66] text-[10px] font-mono font-bold uppercase tracking-widest mb-2.5">
            Experiencia App Nativa
          </span>
          <h2 className="text-xl sm:text-2xl font-extrabold text-white mb-2 leading-tight tracking-tight">Instala Simbionte en tu móvil</h2>
          <p className="text-xs sm:text-sm text-zinc-400 leading-relaxed max-w-[280px] mx-auto">
            Acceso instantáneo, navegación a pantalla completa y notificaciones en tiempo real del CFO.
          </p>
        </div>

        <div className="relative z-10 bg-white/[0.03] border border-white/10 rounded-2xl p-3.5 flex items-center gap-3 mb-6 text-left">
          <div className="p-2 rounded-xl bg-[#7C3AED]/15 border border-[#7C3AED]/30 text-purple-400 shrink-0">
            <ShieldCheck className="w-5 h-5" />
          </div>
          <p className="text-xs font-medium text-zinc-300 leading-snug">
            No ocupa espacio, se instala en <span className="text-white font-semibold">1 segundo</span> y elimina los tiempos de carga del navegador.
          </p>
        </div>

        <div className="relative z-10 flex flex-col gap-3">
          <Button 
            className="w-full font-extrabold h-12 rounded-xl bg-[#00FF66] hover:bg-[#00e65c] text-black shadow-[0_0_20px_rgba(0,255,102,0.25)] active:scale-[0.98] transition-all text-sm" 
            onClick={onInstall}
          >
            Instalar Simbionte
          </Button>
          <Button 
            variant="ghost" 
            className="w-full text-zinc-400 hover:text-white hover:bg-white/5 h-10 rounded-xl text-xs sm:text-sm font-medium"
            onClick={onClose}
          >
            Quizás más tarde
          </Button>
        </div>
      </div>
    </div>
  );
}
