'use client';

import React, { useEffect, useRef, useState, Suspense } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { authApi } from '@/features/auth/api/authApi';
import { useAuthStore } from '@/stores/authStore';
import { useBaselineStore } from '@/stores/baselineStore';
import { useEfficiencyStore } from '@/stores/efficiencyStore';
import { usePOSStore } from '@/stores/posStore';
import { getPostAuthRoute } from '@/lib/authRouting';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';

function GoogleCallbackContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { setAuth } = useAuthStore();
  const [statusText, setStatusText] = useState('Verificando credenciales con Google...');
  const hasProcessedRef = useRef(false);
  const isMountedRef = useRef(true);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (hasProcessedRef.current) return;
    hasProcessedRef.current = true;

    const processOAuth = async () => {
      const oauthError = searchParams?.get('error');
      const code = searchParams?.get('code') || null;
      const returnedState = searchParams?.get('state') || null;
      let expectedState: string | null = null;

      if (typeof window !== 'undefined') {
        expectedState = sessionStorage.getItem('google_oauth_state');
        sessionStorage.removeItem('google_oauth_state');
      }

      try {
        if (oauthError) {
          throw new Error('Acceso con Google cancelado o denegado.');
        }

        if (!returnedState || !expectedState || returnedState !== expectedState) {
          throw new Error('Estado OAuth inválido o expirado. Inicia sesión nuevamente.');
        }

        if (!code) {
          throw new Error('No se recibió código de autorización de Google');
        }

        setStatusText('Autenticando en Simbionte OS...');

        const callbackUrl = `${window.location.origin}/api/auth/callback/google`;
        const res = await authApi.loginWithGoogle({
          code,
          callback_url: callbackUrl,
        });

        if (!isMountedRef.current) return;

        // Obtener perfil consolidado (preferir .user incluido en la respuesta)
        const profileInfo = res.user ?? (await authApi.getProfile(res.access));

        if (!isMountedRef.current) return;

        useBaselineStore.getState().reset();
        useEfficiencyStore.getState().reset();
        usePOSStore.getState().reset();
        setAuth(res.access, res.refresh, profileInfo);

        let storedRedirect: string | null = null;
        if (typeof window !== 'undefined') {
          storedRedirect = sessionStorage.getItem('post_auth_redirect');
          sessionStorage.removeItem('post_auth_redirect');
        }
        const redirectParam = searchParams?.get('redirect') || storedRedirect;
        const targetRoute = getPostAuthRoute(profileInfo, redirectParam);
        if (targetRoute === '/register/onboarding') {
          toast.info('Completa los datos de tu restaurante para comenzar');
        } else {
          toast.success('Sesión iniciada correctamente con Google');
        }

        router.replace(targetRoute);
      } catch (err: unknown) {
        if (!isMountedRef.current) return;
        const msg = err instanceof Error ? err.message : 'Error durante el inicio con Google';
        toast.error(msg);
        router.replace('/login');
      }
    };

    void processOAuth();
  }, [router, searchParams, setAuth]);

  return (
    <div className="min-h-screen bg-black flex flex-col items-center justify-center p-4">
      <div className="flex flex-col items-center gap-4 p-8 bg-zinc-950 border border-white/5 rounded-2xl shadow-2xl">
        <Loader2 className="w-10 h-10 text-purple-500 animate-spin" />
        <p className="text-zinc-300 font-medium text-sm">{statusText}</p>
        <span className="text-zinc-600 text-xs">Por favor, espera un momento...</span>
      </div>
    </div>
  );
}

export default function GoogleCallbackPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-black flex items-center justify-center">
          <Loader2 className="w-8 h-8 text-purple-500 animate-spin" />
        </div>
      }
    >
      <GoogleCallbackContent />
    </Suspense>
  );
}
