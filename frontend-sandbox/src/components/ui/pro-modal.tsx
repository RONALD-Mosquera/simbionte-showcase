import { Lock } from 'lucide-react';

export function ProModal({ isOpen, onClose }: { isOpen: boolean, onClose: () => void }) {
  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={onClose} />
      <div className="relative bg-[#0a0a0a] border border-white/10 p-6 rounded-3xl max-w-xs w-full shadow-[0_0_40px_rgba(168,85,247,0.15)] text-center transform transition-all animate-in fade-in zoom-in-95 duration-200 overflow-hidden">
         {/* Internal glow */}
         <div className="absolute top-0 inset-x-0 h-px bg-gradient-to-r from-transparent via-purple-500/50 to-transparent" />
         
         <div className="w-16 h-16 bg-purple-500/10 rounded-full flex items-center justify-center mx-auto mb-4 border border-purple-500/20 relative group">
             <div className="absolute inset-0 bg-purple-500/20 blur-md rounded-full group-hover:bg-purple-500/30 transition-colors" />
             <Lock className="w-8 h-8 text-purple-400 relative z-10" />
         </div>
         <h3 className="text-[18px] font-bold text-white mb-2 tracking-tight">Función Exclusiva</h3>
         <p className="text-muted-foreground text-[14px] mb-6 leading-relaxed">Esta función es exclusiva de la versión <b>Simbionte PRO.</b></p>
         <div className="flex flex-col gap-2">
           <button onClick={() => window.location.href = "/upgrade"} className="w-full py-3 bg-gradient-to-r from-purple-500 to-indigo-500 hover:from-purple-600 hover:to-indigo-600 shadow-[0_0_15px_rgba(168,85,247,0.4)] text-white rounded-xl font-bold transition-all text-[14px] flex items-center justify-center gap-2">
             Desbloquear PRO
           </button>
           <button onClick={onClose} className="w-full py-3 bg-white/5 hover:bg-white/10 text-muted-foreground rounded-xl font-medium transition-colors text-[14px]">
              Quizás más tarde
           </button>
         </div>
      </div>
    </div>
  );
}
