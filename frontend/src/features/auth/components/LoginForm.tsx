"use client";

import React, { useState, useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { LoginFormSchema, LoginFormValues } from '../types';
import { authApi } from '../api/authApi';
import { webauthnService } from '../services/webauthnService';
import { useAuthStore } from '@/stores/authStore';
import { useBaselineStore } from '@/stores/baselineStore';
import { useEfficiencyStore } from '@/stores/efficiencyStore';
import { usePOSStore } from '@/stores/posStore';
import {
  Lock,
  User as UserIcon,
  Loader2,
  ArrowRight,
  Fingerprint,
  ChevronDown,
  ChevronUp,
  ShieldCheck,
} from 'lucide-react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { toast } from 'sonner';
import { getPostAuthRoute, createOAuthState, isSafeInternalRoute } from '@/lib/authRouting';

function readSafeRedirectParam(): string | null {
  if (typeof window === 'undefined') return null;
  const candidate = new URLSearchParams(window.location.search).get('redirect');
  return isSafeInternalRoute(candidate) ? candidate.trim() : null;
}

function resetPreviousTenantState(): void {
  useBaselineStore.getState().reset();
  useEfficiencyStore.getState().reset();
  usePOSStore.getState().reset();
  try {
    localStorage.removeItem('user_avatar');
  } catch {
    // Ignorar errores de acceso a localStorage
  }
}

export function LoginForm() {
  const { setAuth } = useAuthStore();
  const router = useRouter();

  const [isPasskeySupported, setIsPasskeySupported] = useState<boolean>(true);
  const [isPasskeyLoading, setIsPasskeyLoading] = useState<boolean>(false);
  const [isGoogleLoading, setIsGoogleLoading] = useState<boolean>(false);
  const [showPasswordFallback, setShowPasswordFallback] = useState<boolean>(false);

  const {
    register,
    handleSubmit,
    watch,
    formState: { errors, isSubmitting },
  } = useForm<LoginFormValues>({
    resolver: zodResolver(LoginFormSchema),
    defaultValues: {
      email: '',
      password: '',
    },
  });

  const emailValue = watch('email');

  useEffect(() => {
    webauthnService.isSupported().then((supported) => {
      setIsPasskeySupported(supported);
    });
  }, []);

  // ─── 1. Login con Passkey / Huella / FaceID ──────────────────────────────
  const handlePasskeyLogin = async () => {
    if (!emailValue || !emailValue.trim()) {
      toast.error('Introduce tu correo electrónico para verificar tu Passkey.');
      return;
    }

    setIsPasskeyLoading(true);
    try {
      const res = await webauthnService.loginWithPasskey(emailValue);
      const profileInfo = res.user ?? (await authApi.getProfile(res.access));

      // Guardar sesión consolidada
      resetPreviousTenantState();
      setAuth(res.access, res.refresh, profileInfo);
      toast.success('¡Autenticación biométrica exitosa!');
      router.replace(getPostAuthRoute(profileInfo, readSafeRedirectParam()));
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Error de autenticación biométrica';
      toast.error(msg);
      // Si falla o no tiene passkey, sugerir el formulario tradicional
      setShowPasswordFallback(true);
    } finally {
      setIsPasskeyLoading(false);
    }
  };

  // ─── 2. Login con Google SSO (Authorization Code + CSRF state) ─────────────
  const handleGoogleLogin = () => {
    const clientId = process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID;
    if (!clientId) {
      toast.error('Google OAuth no está configurado en este entorno.');
      return;
    }

    setIsGoogleLoading(true);
    useAuthStore.getState().logout();
    try {
      localStorage.removeItem('user_avatar');
      localStorage.removeItem('mockRestaurantData');
      localStorage.removeItem('mockBaselineState');
    } catch {
      // Ignorar errores de acceso a localStorage
    }
    const state = createOAuthState();
    sessionStorage.setItem('google_oauth_state', state);
    const safeRedirect = readSafeRedirectParam();
    if (safeRedirect) {
      sessionStorage.setItem('post_auth_redirect', safeRedirect);
    } else {
      sessionStorage.removeItem('post_auth_redirect');
    }

    const redirectUri = `${window.location.origin}/api/auth/callback/google`;
    const scope = 'openid email profile';
    const googleAuthUrl = `https://accounts.google.com/o/oauth2/v2/auth?client_id=${encodeURIComponent(
      clientId
    )}&redirect_uri=${encodeURIComponent(
      redirectUri
    )}&response_type=code&scope=${encodeURIComponent(scope)}&state=${encodeURIComponent(
      state
    )}&prompt=select_account`;

    window.location.href = googleAuthUrl;
  };

  // ─── 3. Login Tradicional (Fallback) ──────────────────────────────────────
  const onPasswordSubmit = async (data: LoginFormValues) => {
    try {
      const res = await authApi.login(data);
      const profileInfo = await authApi.getProfile(res.access);

      resetPreviousTenantState();
      setAuth(res.access, res.refresh, profileInfo);
      toast.success('Sesión iniciada correctamente');
      router.replace(getPostAuthRoute(profileInfo, readSafeRedirectParam()));
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Error de autenticación';
      toast.error(msg);
    }
  };

  return (
    <div className="w-full max-w-md mx-auto relative group">
      {/* Glow effect */}
      <div className="absolute -inset-1 bg-gradient-to-r from-purple-600 via-indigo-600 to-purple-900 rounded-2xl blur opacity-25 group-hover:opacity-40 transition duration-1000 group-hover:duration-200"></div>

      <div className="relative bg-zinc-950 border border-white/5 rounded-2xl p-5 md:p-8 shadow-2xl">
        <div className="mb-6 text-center animate-in fade-in slide-in-from-bottom-2 duration-700 delay-150">
          <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-purple-500/10 border border-purple-500/20 text-purple-300 text-xs font-semibold mb-3">
            <ShieldCheck className="w-3.5 h-3.5 text-purple-400" />
            Acceso Passwordless Blindado
          </div>
          <h2 className="text-2xl md:text-3xl font-bold text-white tracking-tight">Bienvenido</h2>
          <p className="text-zinc-400 mt-1 text-xs md:text-sm">
            Ingresa a tu cuenta sin recordar contraseñas
          </p>
        </div>

        {/* Campo de Correo Electrónico Unificado */}
        <div className="space-y-4">
          <div className="space-y-1 relative">
            <label className="text-[10px] md:text-xs font-semibold text-zinc-400 uppercase tracking-wider ml-1">
              Correo Electrónico
            </label>
            <div className="relative flex items-center">
              <UserIcon className="absolute left-3 w-5 h-5 text-zinc-500" />
              <input
                {...register('email')}
                type="email"
                disabled={isSubmitting || isPasskeyLoading || isGoogleLoading}
                className={`w-full bg-black/50 border ${
                  errors.email
                    ? 'border-red-500/50 focus:border-red-500'
                    : 'border-white/10 focus:border-purple-500/50'
                } rounded-xl py-2.5 md:py-3 pl-11 pr-4 text-white placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-purple-500/50 transition-all text-sm`}
                placeholder="tu@email.com"
              />
            </div>
            {errors.email && <p className="text-red-400 text-xs mt-1 ml-1">{errors.email.message}</p>}
          </div>

          {/* BOTÓN PRINCIPAL 1: Passkey / Biometría (Huella o FaceID) */}
          {isPasskeySupported && (
            <button
              type="button"
              onClick={handlePasskeyLogin}
              disabled={isPasskeyLoading || isSubmitting || isGoogleLoading}
              className="w-full bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 text-white font-semibold py-3 px-4 rounded-xl transition-all duration-200 flex items-center justify-center gap-2.5 border border-purple-400/30 shadow-lg shadow-purple-900/30 disabled:opacity-50 disabled:cursor-not-allowed group cursor-pointer"
            >
              {isPasskeyLoading ? (
                <>
                  <Loader2 className="w-5 h-5 animate-spin" />
                  <span>Esperando sensor biométrico...</span>
                </>
              ) : (
                <>
                  <Fingerprint className="w-5 h-5 text-purple-200 group-hover:scale-110 transition-transform" />
                  <span>Acceder con Huella o FaceID</span>
                </>
              )}
            </button>
          )}

          {/* BOTÓN PRINCIPAL 2: Google SSO */}
          <button
            type="button"
            onClick={handleGoogleLogin}
            disabled={isGoogleLoading || isPasskeyLoading || isSubmitting}
            className="w-full bg-white/5 hover:bg-white/10 text-zinc-200 font-medium py-2.5 md:py-3 px-4 rounded-xl transition-all duration-200 flex items-center justify-center gap-3 border border-white/10 hover:border-white/20 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer text-sm"
          >
            {isGoogleLoading ? (
              <Loader2 className="w-5 h-5 animate-spin text-zinc-400" />
            ) : (
              <svg className="w-4 h-4" viewBox="0 0 24 24">
                <path
                  fill="#4285F4"
                  d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
                />
                <path
                  fill="#34A853"
                  d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
                />
                <path
                  fill="#FBBC05"
                  d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
                />
                <path
                  fill="#EA4335"
                  d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
                />
              </svg>
            )}
            <span>Continuar con Google</span>
          </button>
        </div>

        {/* Divisor & Toggle para Contraseña Tradicional */}
        <div className="mt-6 pt-4 border-t border-white/5">
          <button
            type="button"
            onClick={() => setShowPasswordFallback(!showPasswordFallback)}
            className="w-full flex items-center justify-between text-xs text-zinc-500 hover:text-zinc-300 transition-colors py-1 cursor-pointer"
          >
            <span>O utilizar contraseña tradicional</span>
            {showPasswordFallback ? (
              <ChevronUp className="w-4 h-4" />
            ) : (
              <ChevronDown className="w-4 h-4" />
            )}
          </button>

          {showPasswordFallback && (
            <form onSubmit={handleSubmit(onPasswordSubmit)} className="mt-4 space-y-3 animate-in fade-in slide-in-from-top-2 duration-300">
              <div className="space-y-1 relative">
                <label className="text-[10px] font-semibold text-zinc-400 uppercase tracking-wider ml-1">
                  Contraseña
                </label>
                <div className="relative flex items-center">
                  <Lock className="absolute left-3 w-4 h-4 text-zinc-500" />
                  <input
                    {...register('password')}
                    type="password"
                    disabled={isSubmitting}
                    className={`w-full bg-black/50 border ${
                      errors.password
                        ? 'border-red-500/50 focus:border-red-500'
                        : 'border-white/10 focus:border-purple-500/50'
                    } rounded-xl py-2 pl-10 pr-4 text-white text-sm placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-purple-500/50 transition-all`}
                    placeholder="••••••••"
                  />
                </div>
                {errors.password && (
                  <p className="text-red-400 text-xs mt-1 ml-1">{errors.password.message}</p>
                )}
              </div>

              <button
                type="submit"
                disabled={isSubmitting}
                className="w-full bg-zinc-800 hover:bg-zinc-700 text-white font-medium py-2.5 px-4 rounded-xl transition-all duration-200 flex items-center justify-center gap-2 text-xs border border-white/10 disabled:opacity-50 cursor-pointer"
              >
                {isSubmitting ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <>
                    <span>Entrar con contraseña</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </>
                )}
              </button>
            </form>
          )}
        </div>

        <p className="mt-5 text-center text-[11px] text-zinc-500 leading-relaxed">
          Al continuar, aceptas nuestros{' '}
          <a
            href="https://www.simbionte.net/terminos/"
            target="_blank"
            rel="noopener noreferrer"
            className="text-zinc-300 hover:text-purple-300 underline underline-offset-2 transition-colors"
          >
            Términos y Condiciones
          </a>{' '}
          y{' '}
          <a
            href="https://www.simbionte.net/privacidad/"
            target="_blank"
            rel="noopener noreferrer"
            className="text-zinc-300 hover:text-purple-300 underline underline-offset-2 transition-colors"
          >
            Política de Privacidad
          </a>
          .
        </p>

        <div className="mt-4 text-center text-xs text-zinc-500">
          ¿No tienes una cuenta?{' '}
          <Link href="/register" className="text-purple-400 hover:text-purple-300 transition-colors font-medium">
            Solicitar acceso
          </Link>
        </div>
      </div>
    </div>
  );
}
