'use client';

import React, { useState } from 'react';
import { usePathname } from 'next/navigation';
import { MessageSquare, Star, X, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { toast } from 'sonner';
import { BASE_URL, authorizedFetch } from '@/services/api';
import { useAuthStore } from '@/stores/authStore';
import {
  isAdvisorPortalPath,
  isAuthOrCallbackPath,
  isBankingCallbackPath,
  isBaselineOnboardingPath,
} from '@/lib/authRouting';

export function BetaFeedbackWidget() {
  const pathname = usePathname();
  const accessToken = useAuthStore((s) => s.accessToken);
  const user = useAuthStore((s) => s.user);
  const [isOpen, setIsOpen] = useState(false);

  // Visible en todas las rutas autenticadas de la app principal (oculto en login/onboarding/advisor)
  const isVisibleRoute =
    Boolean(accessToken && user) &&
    !isAuthOrCallbackPath(pathname) &&
    !isBaselineOnboardingPath(pathname) &&
    !isAdvisorPortalPath(pathname) &&
    !isBankingCallbackPath(pathname);

  const [rating, setRating] = useState(0);
  const [hoveredRating, setHoveredRating] = useState(0);
  const [message, setMessage] = useState('');
  const [whatsapp, setWhatsapp] = useState('');
  const [isLoading, setIsLoading] = useState(false);

  const resetForm = () => {
    setRating(0);
    setHoveredRating(0);
    setMessage('');
    setWhatsapp('');
  };

  const handleClose = () => {
    setIsOpen(false);
    resetForm();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (rating === 0 || !message.trim()) return;

    setIsLoading(true);
    try {
      const res = await authorizedFetch(`${BASE_URL}/api/v1/auth/user-feedback/`, {
        method: 'POST',
        body: JSON.stringify({
          rating,
          message: message.trim(),
          whatsapp: whatsapp.trim(),
          page_path: pathname || '/',
        }),
      });

      if (!res.ok) throw new Error('Error en el servidor');

      // Éxito: cerramos y disparamos el Toast Premium Dark
      handleClose();
      toast.success('Feedback enviado con éxito', {
        description: 'Gracias por ayudarnos a mejorar Simbionte.',
        duration: 5000,
        style: {
          background: '#0f0f0f',
          border: '1px solid #27272a',
          color: '#f4f4f5',
        },
      });
    } catch {
      toast.error('No se pudo enviar el feedback', {
        description: 'Comprueba tu conexión e inténtalo de nuevo.',
        style: {
          background: '#0f0f0f',
          border: '1px solid #27272a',
          color: '#f4f4f5',
        },
      });
    } finally {
      setIsLoading(false);
    }
  };

  if (!isVisibleRoute) return null;

  return (
    <div className="fixed bottom-20 md:bottom-6 right-4 sm:right-6 z-40 flex flex-col items-end">
      {isOpen && (
        <Card className="mb-4 w-[calc(100vw-2rem)] max-w-80 p-4 sm:p-5 bg-zinc-950/98 backdrop-blur-xl border-zinc-800 shadow-2xl shadow-black/60 animate-in slide-in-from-bottom-5">
          <div className="flex justify-between items-center mb-4">
            <h3 className="font-bold text-zinc-100">Danos tu opinión</h3>
            <button onClick={handleClose} className="text-zinc-500 hover:text-zinc-200 transition-colors">
              <X className="w-5 h-5" />
            </button>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            {/* Estrellas */}
            <div className="space-y-2">
              <label className="text-sm font-medium text-zinc-300">1. Valora tu experiencia</label>
              <div className="flex gap-1">
                {[1, 2, 3, 4, 5].map((star) => (
                  <button
                    key={star}
                    type="button"
                    onClick={() => setRating(star)}
                    onMouseEnter={() => setHoveredRating(star)}
                    onMouseLeave={() => setHoveredRating(0)}
                    className="p-1 transition-all duration-100"
                  >
                    <Star
                      className={`w-6 h-6 transition-colors ${
                        (hoveredRating || rating) >= star
                          ? 'text-yellow-400 fill-yellow-400'
                          : 'text-zinc-600 fill-transparent'
                      }`}
                    />
                  </button>
                ))}
              </div>
            </div>

            {/* Mensaje */}
            <div className="space-y-2">
              <label className="text-sm font-medium text-zinc-300">
                2. ¿Qué funcionalidad echas en falta o te ha gustado más?
              </label>
              <Textarea
                placeholder="Escribe aquí..."
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                className="resize-none bg-zinc-900 border-zinc-800 text-zinc-100 placeholder:text-zinc-600 h-24 focus:border-zinc-600"
                required
              />
            </div>

            {/* WhatsApp */}
            <div className="space-y-1">
              <label className="text-sm font-medium text-emerald-400">¿Quieres acceso prioritario?</label>
              <p className="text-xs text-zinc-500">Déjanos tu WhatsApp (opcional)</p>
              <Input
                type="tel"
                placeholder="+34 600 000 000"
                value={whatsapp}
                onChange={(e) => setWhatsapp(e.target.value)}
                className="bg-zinc-900 border-zinc-800 text-zinc-100 placeholder:text-zinc-600 focus:border-zinc-600"
              />
            </div>

            <Button
              type="submit"
              className="w-full bg-emerald-600 hover:bg-emerald-500 text-white font-bold h-11 transition-all"
              disabled={rating === 0 || !message.trim() || isLoading}
            >
              {isLoading ? (
                <span className="flex items-center gap-2">
                  <Loader2 className="w-4 h-4 animate-spin" /> Enviando...
                </span>
              ) : (
                'Enviar Feedback'
              )}
            </Button>
          </form>
        </Card>
      )}

      <Button
        onClick={() => setIsOpen(!isOpen)}
        aria-label="Abrir formulario de feedback Beta"
        className="rounded-full shadow-lg shadow-emerald-900/30 bg-emerald-600 hover:bg-emerald-500 text-white font-semibold h-11 px-4 text-xs sm:text-sm gap-2 transition-all"
      >
        <MessageSquare className="w-4 h-4" />
        Dar Feedback
      </Button>
    </div>
  );
}
