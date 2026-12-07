"use client";

import { useEffect, useRef } from 'react';
import { useAuthStore } from '@/stores/authStore';
import { useRouter, usePathname } from 'next/navigation';
import { toast } from 'sonner';
import { isAdvisorPortalPath, isAuthOrCallbackPath } from '@/lib/authRouting';

const IDLE_TIMEOUT = 10 * 60 * 1000; // 10 minutes (600,000 ms)

export const useIdleTimeout = () => {
  const { isAuthenticated, logout } = useAuthStore();
  const router = useRouter();
  const pathname = usePathname();
  const timerRef = useRef<NodeJS.Timeout | null>(null);

  useEffect(() => {
    const handleLogout = () => {
      if (isAuthenticated) {
        logout();
        toast.info('Sesión cerrada por inactividad');
        router.push('/login');
      }
    };

    const resetTimer = () => {
      if (timerRef.current) {
        clearTimeout(timerRef.current);
      }
      
      // Solo configurar el temporizador si estamos autenticados y NO estamos en rutas de autenticación/callback/advisor
      if (isAuthenticated && !isAuthOrCallbackPath(pathname) && !isAdvisorPortalPath(pathname)) {
        timerRef.current = setTimeout(handleLogout, IDLE_TIMEOUT);
      }
    };

    const events = ['mousemove', 'keydown', 'wheel', 'touchstart'];

    // Iniciar temporizador al montar
    resetTimer();

    // Añadir listeners para detectar actividad
    events.forEach((event) => {
      window.addEventListener(event, resetTimer);
    });

    return () => {
      // Limpiar listeners y temporizador al desmontar
      events.forEach((event) => {
        window.removeEventListener(event, resetTimer);
      });
      if (timerRef.current) {
        clearTimeout(timerRef.current);
      }
    };
  }, [isAuthenticated, pathname, logout, router]);

  return null;
};
