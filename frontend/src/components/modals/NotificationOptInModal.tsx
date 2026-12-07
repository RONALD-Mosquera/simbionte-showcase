'use client';

import React, { useState } from 'react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Bell, ShieldCheck, X, AlertTriangle, ArrowRight } from 'lucide-react';
import { subscribeUserToPush } from '@/services/notifications';
import { toast } from 'sonner';
import { useRouter } from 'next/navigation';

interface NotificationOptInModalProps {
  isVisible: boolean;
  onClose: () => void;
}

export function NotificationOptInModal({ isVisible, onClose }: NotificationOptInModalProps) {
  const [isSubscribing, setIsSubscribing] = useState(false);
  const [errorContext, setErrorContext] = useState<{ code: string, message: string } | null>(null);
  const router = useRouter();

  const handleOptIn = async () => {
    try {
      setIsSubscribing(true);
      setErrorContext(null);
      await subscribeUserToPush();
      
      toast.success('¡Alertas del CFO activadas con éxito!');
      onClose();
    } catch (error: unknown) {
      const err = error as { code?: string; message?: string } | null;
      if (err?.code) {
         setErrorContext({ code: err.code, message: err.message || 'Error al activar notificaciones' });
      } else {
         toast.error('Ocurrió un error inesperado al activar las notificaciones.');
         onClose();
      }
    } finally {
      setIsSubscribing(false);
    }
  };

  const handleGoToGuide = () => {
    onClose();
    router.push('/notifications-guide');
  };

  if (!isVisible) return null;

  return (
    <div 
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/75 backdrop-blur-md p-4 animate-in fade-in duration-300"
      onClick={onClose}
    >
      <Card 
        className="max-w-sm w-full p-6 relative bg-[#09090B]/95 backdrop-blur-xl border border-white/10 rounded-3xl shadow-[0_20px_60px_rgba(0,0,0,0.85)] animate-in zoom-in-95 duration-300 overflow-hidden text-center"
        onClick={(e) => e.stopPropagation()}
      >
        <button 
          onClick={onClose}
          className="absolute top-4 right-4 p-1 text-zinc-400 hover:text-white transition-colors z-10"
        >
          <X size={20} />
        </button>

        {errorContext ? (
           <div className="flex flex-col items-center text-center mt-2 mb-2 animate-in fade-in slide-in-from-right-4">
              <div className="w-16 h-16 bg-gradient-to-br from-yellow-500/20 to-orange-500/20 rounded-full flex items-center justify-center mb-4 border border-yellow-500/30">
                <AlertTriangle className="w-8 h-8 text-yellow-400" />
              </div>
              <h2 className="text-xl font-bold text-white mb-2">
                {errorContext.code === 'NOT_ENABLED' ? 'Notificaciones en Camino' : 'Requiere Configuración Manual'}
              </h2>
              <p className="text-sm text-zinc-400 mb-6 px-2">
                {errorContext.code === 'INSECURE_CONTEXT'
                  ? 'Las notificaciones nativas requieren una conexión segura (HTTPS). No te preocupes, hemos creado una guía para activarlas.'
                  : errorContext.code === 'PERMISSION_DENIED'
                    ? 'Tu navegador requiere permisos explícitos para recibir alertas financieras del CFO.'
                    : errorContext.message
                }
              </p>
              
              <div className="flex flex-col gap-3 w-full">
                {(errorContext.code === 'INSECURE_CONTEXT' || errorContext.code === 'PERMISSION_DENIED') && (
                  <Button 
                    className="w-full font-bold h-12 bg-zinc-100 hover:bg-white text-zinc-900 shadow-[0_0_15px_rgba(255,255,255,0.1)] transition-all flex items-center justify-center gap-2" 
                    onClick={handleGoToGuide}
                  >
                    Ver Guía de Activación <ArrowRight size={16} />
                  </Button>
                )}
                <Button 
                  variant="ghost" 
                  className="w-full text-zinc-400 hover:text-white"
                  onClick={onClose}
                >
                  {errorContext.code === 'NOT_ENABLED' ? 'Entendido' : 'Omitir por ahora'}
                </Button>
              </div>
           </div>
        ) : (
           <>
              <div className="flex flex-col items-center text-center mt-2 mb-6">
                <div className="w-16 h-16 bg-gradient-to-br from-indigo-500/20 to-purple-500/20 rounded-full flex items-center justify-center mb-4 border border-indigo-500/30">
                  <Bell className="w-8 h-8 text-indigo-400" />
                </div>
                <h2 className="text-2xl font-bold text-white mb-2">Tu CFO siempre contigo</h2>
                <p className="text-sm text-zinc-400">
                  Activa las notificaciones para recibir sugerencias de ahorro y alertas financieras en tiempo real. Actuaremos al instante ante riesgos.
                </p>
              </div>

              <div className="bg-indigo-500/10 border border-indigo-500/20 rounded-xl p-3 flex items-start gap-3 mb-6">
                <ShieldCheck className="w-5 h-5 text-indigo-400 shrink-0 mt-0.5" />
                <p className="text-xs font-medium text-indigo-300/80 text-left">
                  Aviso Anti-Spam: Solo te enviaremos notificaciones críticas sobre el flujo de caja, desviaciones de coste y consejos de rentabilidad aplicables hoy.
                </p>
              </div>

              <div className="flex flex-col gap-3">
                <Button 
                  className="w-full font-bold h-12 bg-indigo-600 hover:bg-indigo-500 text-white" 
                  onClick={handleOptIn}
                  disabled={isSubscribing}
                >
                  {isSubscribing ? 'Activando...' : 'Activar Alertas del CFO'}
                </Button>
                <Button 
                  variant="ghost" 
                  className="w-full text-zinc-400 hover:text-white"
                  onClick={onClose}
                >
                  Quizás más tarde
                </Button>
              </div>
           </>
        )}
      </Card>
    </div>
  );
}
