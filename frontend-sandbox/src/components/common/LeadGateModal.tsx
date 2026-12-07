'use client';

import { useState, useEffect } from 'react';
import { useAuthStore } from '@/stores/authStore';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Lock, AlertTriangle } from 'lucide-react';
import { toast } from 'sonner';

/**
 * Sanitiza texto recortando espacios, limitando longitud a 60 caracteres
 * y neutralizando caracteres iniciales que provocan inyección de fórmulas (=, +, -, @).
 */
const sanitizeInput = (val: string): string => {
  const trimmed = val.trim().slice(0, 60);
  if (/^[=+\-@]/.test(trimmed)) {
    return `'${trimmed}`;
  }
  return trimmed;
};

/**
 * LeadGateModal: A "Soft Gate" that captures WhatsApp leads from 
 * unauthenticated users before they can interact with the sandbox.
 */
export function LeadGateModal() {
  const { isLeadCaptured, isAuthenticated, isHydrated, setLeadCaptured } = useAuthStore();
  const [nombre, setNombre] = useState('');
  const [restaurante, setRestaurante] = useState('');
  const [whatsapp, setWhatsapp] = useState('');
  const [referido, setReferido] = useState('');
  const [consent, setConsent] = useState(false);
  
  const [loading, setLoading] = useState(false);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  // Avoid SSR mismatch and hide if user is authorized or has already paid the "peaje"
  if (!mounted || !isHydrated || isLeadCaptured || isAuthenticated) {
    return null;
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanNombre = sanitizeInput(nombre);
    const cleanRestaurante = sanitizeInput(restaurante);
    const cleanReferido = sanitizeInput(referido);
    const cleanWhatsapp = whatsapp.trim().replace(/\s+/g, '');

    if (!cleanNombre || !cleanRestaurante || !cleanWhatsapp || !consent) {
      toast.error('Por favor completa todos los campos requeridos y acepta la cláusula RGPD.');
      return;
    }

    // Validación estricta de WhatsApp (formato internacional)
    const whatsappRegex = /^\+?[0-9]{9,15}$/;
    if (!whatsappRegex.test(cleanWhatsapp)) {
      toast.error('Formato de terminal inválido. Revisa el número de WhatsApp.');
      return;
    }
    
    setLoading(true);
    
const API_URL = (process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000').replace(/\/+$/, '');

    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 6000);

      try {
        const apiRes = await fetch(`${API_URL}/api/v1/auth/leads/capture/`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            name: cleanNombre,
            restaurant_name: cleanRestaurante,
            whatsapp: cleanWhatsapp.slice(0, 30),
            utm_source: cleanReferido || 'sandbox_gate',
            utm_campaign: 'sandbox_gate',
          }),
          signal: controller.signal,
        });

        if (!apiRes.ok && apiRes.status >= 400 && apiRes.status < 500) {
          const errPayload = (await apiRes.json().catch(() => null)) as { whatsapp?: unknown } | null;
          const isDuplicateWhatsapp = Boolean(errPayload && 'whatsapp' in errPayload);
          if (!isDuplicateWhatsapp) {
            throw new Error('Lead capture validation failed');
          }
        }
      } catch (err) {
        if (err instanceof Error && err.message === 'Lead capture validation failed') {
          throw err;
        }
        // Fallback elegante si el backend no está accesible en el entorno Sandbox estático
      } finally {
        clearTimeout(timeoutId);
      }

      const webhookUrl = process.env.NEXT_PUBLIC_N8N_WEBHOOK_URL;
      const isPlaceholderWebhook = !webhookUrl || webhookUrl.includes('tudominio.com') || webhookUrl.includes('example.com');
      
      if (!isPlaceholderWebhook) {
        const response = await fetch(webhookUrl, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            nombre: cleanNombre,
            restaurante: cleanRestaurante,
            whatsapp: cleanWhatsapp,
            referido: cleanReferido,
            consentimiento_rgpd: true,
            source: "sandbox_gate"
          }),
        });

        if (!response.ok) {
          throw new Error('Network response was not ok');
        }
      }
      
      setLeadCaptured(true);
      toast.success('Terminal inicializado correctamente. Acceso concedido.');
    } catch {
      toast.error('Error al inicializar el terminal. Reintenta la conexión.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-[200] bg-zinc-950/90 backdrop-blur-xl flex items-center justify-center p-6 animate-in fade-in duration-500">
      <Card className="max-w-md w-full bg-zinc-900 border-zinc-800 p-8 shadow-[0_0_50px_rgba(0,0,0,0.5)] border-t-[#ccff00]/20">
        <div className="flex flex-col items-center text-center space-y-6">
          <div className="w-16 h-16 rounded-2xl bg-[#ccff00]/10 flex items-center justify-center mb-2">
            <Lock className="w-8 h-8 text-[#ccff00]" />
          </div>
          
          <div className="space-y-2">
            <h2 className="text-2xl font-black text-white tracking-[0.1em] uppercase">
              Inicializando Terminal
            </h2>
            <p className="text-zinc-400 text-sm leading-relaxed px-4">
              Introduce tu número de WhatsApp para desbloquear el simulador y ver cómo la IA protege tus márgenes.
            </p>
          </div>

          <form onSubmit={handleSubmit} className="w-full space-y-4">
            <div className="space-y-4 text-left">
              <div className="space-y-1">
                <label className="text-[10px] font-bold text-zinc-500 uppercase tracking-widest ml-1">
                  Nombre Completo
                </label>
                <Input 
                  type="text"
                  placeholder="Ej. John Doe" 
                  value={nombre} 
                  maxLength={60}
                  onChange={e => setNombre(e.target.value.slice(0, 60))}
                  className="bg-black/40 border-zinc-700 h-11 text-white focus:ring-[#ccff00] focus:border-[#ccff00]"
                  required
                />
              </div>

              <div className="space-y-1">
                <label className="text-[10px] font-bold text-zinc-500 uppercase tracking-widest ml-1">
                  Restaurante / Marca
                </label>
                <Input 
                  type="text"
                  placeholder="Ej. Ristorante Napoli" 
                  value={restaurante} 
                  maxLength={60}
                  onChange={e => setRestaurante(e.target.value.slice(0, 60))}
                  className="bg-black/40 border-zinc-700 h-11 text-white focus:ring-[#ccff00] focus:border-[#ccff00]"
                  required
                />
              </div>

              <div className="space-y-1">
                <label className="text-[10px] font-bold text-zinc-500 uppercase tracking-widest ml-1">
                  WhatsApp de contacto
                </label>
                <Input 
                  type="tel"
                  placeholder="+34 600 000 000" 
                  value={whatsapp} 
                  maxLength={20}
                  onChange={e => setWhatsapp(e.target.value)}
                  className="bg-black/40 border-zinc-700 h-11 text-white focus:ring-[#ccff00] focus:border-[#ccff00]"
                  required
                />
                <div className="mt-2 flex items-start gap-2 bg-red-950/20 border border-red-900/30 p-2 rounded-md">
                  <AlertTriangle className="w-4 h-4 text-orange-500 shrink-0 mt-0.5" />
                  <p className="text-[10px] leading-tight text-orange-500/90">
                    El reporte del análisis del simulador y el acceso prioritario se enviarán a este número. Los terminales con números inactivos o falsos serán expulsados del entorno demo automáticamente.
                  </p>
                </div>
              </div>

              <div className="space-y-1">
                <label className="text-[10px] font-bold text-zinc-500 uppercase tracking-widest ml-1">
                  ¿Cómo nos conociste? <span className="text-zinc-700">(Opcional)</span>
                </label>
                <Input 
                  type="text"
                  placeholder="Ej. Instagram, LinkedIn, Recomendación..." 
                  value={referido} 
                  maxLength={60}
                  onChange={e => setReferido(e.target.value.slice(0, 60))}
                  className="bg-black/40 border-zinc-700 h-11 text-white focus:ring-[#ccff00] focus:border-[#ccff00]"
                />
              </div>

              {/* Cláusula RGPD Consentimiento Explícito */}
              <div className="pt-2">
                <label className="flex items-start gap-2.5 text-left cursor-pointer group">
                  <input 
                    type="checkbox"
                    id="rgpd-consent"
                    checked={consent}
                    onChange={e => setConsent(e.target.checked)}
                    className="mt-0.5 h-4 w-4 rounded border-zinc-700 bg-black/40 text-[#ccff00] focus:ring-[#ccff00] accent-[#ccff00] cursor-pointer shrink-0"
                    required
                  />
                  <span className="text-[10px] text-zinc-400 leading-relaxed group-hover:text-zinc-300 transition-colors">
                    Consiento el tratamiento de mis datos según el RGPD. 
                    <br />
                    <span className="text-zinc-500 font-medium">
                      <strong>Responsable:</strong> Celeste Global Ventures LLC. | <strong>Finalidad:</strong> Acceso a la simulación algorítmica y envío de métricas operativas por WhatsApp.
                    </span>
                  </span>
                </label>
              </div>
            </div>
            
            <Button 
              type="submit" 
              disabled={loading || !nombre || !restaurante || !whatsapp || !consent}
              className="w-full h-12 bg-[#ccff00] hover:bg-[#b0db00] text-black font-black tracking-widest uppercase transition-all shadow-[0_0_20px_rgba(204,255,0,0.2)] mt-2"
            >
              {loading ? (
                <span className="flex items-center gap-2">
                  <div className="w-4 h-4 border-2 border-black/20 border-t-black rounded-full animate-spin"></div>
                  Procesando...
                </span>
              ) : (
                "Desbloquear Sandbox"
              )}
            </Button>
          </form>

          <p className="text-[10px] text-zinc-600 font-mono italic">
            * Acceso autorizado para usuarios en fase beta activa.
          </p>
        </div>
      </Card>
    </div>
  );
}
