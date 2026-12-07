'use client';
import React, { useEffect, useState } from 'react';
import { useForm, useWatch } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { RegisterFormSchema, RegisterFormValues } from '../types';
import { authApi } from '../api/authApi';
import { Mail, Lock, Store, FileText, Loader2, ArrowRight, Phone } from 'lucide-react';
import { useRouter, useSearchParams } from 'next/navigation';
import Link from 'next/link';
import { toast } from 'sonner';
import { LegalConsentCheckboxes } from '@/components/legal/LegalConsentCheckboxes';
import { getPostAuthRoute, createOAuthState } from '@/lib/authRouting';
import { useAuthStore } from '@/stores/authStore';
import { useBaselineStore } from '@/stores/baselineStore';
import { useEfficiencyStore } from '@/stores/efficiencyStore';
import { usePOSStore } from '@/stores/posStore';

const SALES_REP_STORAGE_KEY = 'simbionte_sales_rep_code';
const SALES_REP_EVENT = 'simbionte:sales-rep-updated';
const SALES_REP_CODE_RE = /^[A-Za-z0-9_-]{1,64}$/;

export function RegisterForm() {
  const [globalError, setGlobalError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  const [isGoogleLoading, setIsGoogleLoading] = useState(false);
  const router = useRouter();
  const searchParams = useSearchParams();

  useEffect(() => {
    const rawRep =
      searchParams.get('rep')?.trim() ||
      (typeof window !== 'undefined'
        ? new URLSearchParams(window.location.search).get('rep')?.trim() || ''
        : '');
    if (rawRep && SALES_REP_CODE_RE.test(rawRep)) {
      try {
        sessionStorage.setItem(SALES_REP_STORAGE_KEY, rawRep);
        window.dispatchEvent(new Event(SALES_REP_EVENT));
      } catch {
        // Ignorar errores de acceso a sessionStorage
      }
    }
  }, [searchParams]);

  const handleGoogleRegister = () => {
    const clientId = process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID;
    if (!clientId) {
      const msg = 'Google OAuth no está configurado en este entorno.';
      setGlobalError(msg);
      toast.error(msg);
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

  const {
    register,
    control,
    setValue,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<RegisterFormValues>({
    resolver: zodResolver(RegisterFormSchema),
    defaultValues: {
      accept_beta_terms_and_dpa: false,
      accept_anti_hermes_disclaimer: false,
    },
  });

  const acceptBetaTermsAndDpa = Boolean(
    useWatch({ control, name: 'accept_beta_terms_and_dpa' })
  );
  const acceptAntiHermesDisclaimer = Boolean(
    useWatch({ control, name: 'accept_anti_hermes_disclaimer' })
  );

  const onSubmit = async (data: RegisterFormValues) => {
    try {
      setGlobalError(null);
      await authApi.register(data);
      
      // Auto-Login
      const loginRes = await authApi.login({ 
        email: data.email, 
        password: data.password 
      });
      
      // Semáforo - Route Guard
      const profileInfo = await authApi.getProfile(loginRes.access);
      useBaselineStore.getState().reset();
      useEfficiencyStore.getState().reset();
      usePOSStore.getState().reset();
      try {
        localStorage.removeItem('user_avatar');
      } catch {
        // Ignorar errores de acceso a localStorage
      }
      useAuthStore.getState().setAuth(loginRes.access, loginRes.refresh, profileInfo);
      const targetRoute = getPostAuthRoute(profileInfo);

      setSuccess(true);
      
      setTimeout(() => {
        router.replace(targetRoute);
      }, 2000);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Error durante el registro';
      setGlobalError(msg);
    }
  };

  if (success) {
    return (
      <div className="w-full max-w-md mx-auto relative">
        <div className="relative bg-zinc-950 border border-green-500/30 rounded-2xl p-8 shadow-[0_0_30px_rgba(34,197,94,0.1)] text-center">
          <div className="w-16 h-16 bg-green-500/10 rounded-full flex items-center justify-center mx-auto mb-6">
            <svg className="w-8 h-8 text-green-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
            </svg>
          </div>
          <h2 className="text-2xl font-bold text-white mb-2">Registro Exitoso</h2>
          <p className="text-zinc-400 text-sm mb-6">Tu cuenta ha sido creada y configurada correctamente.</p>
          <div className="flex items-center justify-center gap-2 text-green-400 text-sm">
            <Loader2 className="w-4 h-4 animate-spin" />
            Redirigiendo...
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="w-full max-w-xl mx-auto relative group">
      <div className="absolute -inset-1 bg-gradient-to-r from-purple-600 to-purple-900 rounded-2xl blur opacity-25 group-hover:opacity-40 transition duration-1000 group-hover:duration-200"></div>
      
      <div className="relative bg-zinc-950 border border-white/5 rounded-2xl p-8 shadow-2xl">
        <div className="mb-8 text-center">
          <h2 className="text-3xl font-bold text-white tracking-tight">Nuevo Acceso</h2>
          <p className="text-zinc-400 mt-2 text-sm">Configura tu perfil para ingresar al hub central</p>
        </div>

        {globalError && (
          <div className="mb-6 p-4 rounded-xl bg-red-500/10 border border-red-500/20 flex items-center gap-3">
            <div className="w-1.5 h-full absolute left-0 top-0 bottom-0 bg-red-500 rounded-l-xl"></div>
            <p className="text-red-400 text-sm font-medium">{globalError}</p>
          </div>
        )}

        {/* BOTÓN REGISTRARSE CON GOOGLE */}
        <div className="space-y-4 mb-6">
          <button
            type="button"
            onClick={handleGoogleRegister}
            disabled={isGoogleLoading || isSubmitting}
            className="w-full bg-white/5 hover:bg-white/10 text-white font-medium py-3 px-4 rounded-xl transition-all duration-200 flex items-center justify-center gap-3 border border-white/10 hover:border-white/20 disabled:opacity-50 cursor-pointer text-sm shadow-md"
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
            <span>Registrarse con Google</span>
          </button>

          <div className="relative flex items-center justify-center">
            <div className="border-t border-white/5 w-full"></div>
            <span className="bg-zinc-950 px-3 text-[11px] font-semibold text-zinc-500 uppercase tracking-wider relative">
              o registrarse manualmente
            </span>
            <div className="border-t border-white/5 w-full"></div>
          </div>
        </div>

        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="space-y-1 relative">
              <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider ml-1">Nombre</label>
              <div className="relative flex items-center">
                <FileText className="absolute left-3 w-4 h-4 text-zinc-500" />
                <input
                  {...register('first_name')}
                  disabled={isSubmitting}
                  className="w-full bg-black/50 border border-white/5 focus:border-purple-500/50 rounded-xl py-2.5 pl-10 pr-4 text-white placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-purple-500/50 text-sm"
                  placeholder="Ej. Carlos"
                />
              </div>
              {errors.first_name && <p className="text-red-400 text-xs mt-1 ml-1">{errors.first_name.message}</p>}
            </div>

            <div className="space-y-1 relative">
              <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider ml-1">Apellidos</label>
              <div className="relative flex items-center">
                <FileText className="absolute left-3 w-4 h-4 text-zinc-500" />
                <input
                  {...register('last_name')}
                  disabled={isSubmitting}
                  className="w-full bg-black/50 border border-white/5 focus:border-purple-500/50 rounded-xl py-2.5 pl-10 pr-4 text-white placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-purple-500/50 text-sm"
                  placeholder="Ej. Gómez"
                />
              </div>
              {errors.last_name && <p className="text-red-400 text-xs mt-1 ml-1">{errors.last_name.message}</p>}
            </div>
          </div>

          <div className="space-y-1 relative">
            <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider ml-1">Restaurante / Negocio</label>
            <div className="relative flex items-center">
              <Store className="absolute left-3 w-4 h-4 text-zinc-500" />
              <input
                {...register('restaurant_name')}
                disabled={isSubmitting}
                className="w-full bg-black/50 border border-white/5 focus:border-purple-500/50 rounded-xl py-2.5 pl-10 pr-4 text-white placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-purple-500/50 text-sm"
                placeholder="Nombre de tu negocio"
              />
            </div>
            {errors.restaurant_name && <p className="text-red-400 text-xs mt-1 ml-1">{errors.restaurant_name.message}</p>}
          </div>

          <hr className="border-white/5 my-4" />

          <div className="space-y-1 relative">
            <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider ml-1">Email</label>
            <div className="relative flex items-center">
              <Mail className="absolute left-3 w-4 h-4 text-zinc-500" />
              <input
                {...register('email')}
                type="email"
                disabled={isSubmitting}
                className="w-full bg-black/50 border border-white/5 focus:border-purple-500/50 rounded-xl py-2.5 pl-10 pr-4 text-white placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-purple-500/50 text-sm"
                placeholder="correo@ejemplo.com"
              />
            </div>
            {errors.email && <p className="text-red-400 text-xs mt-1 ml-1">{errors.email.message}</p>}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="space-y-1 relative">
              <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider ml-1">Contraseña</label>
              <div className="relative flex items-center">
                <Lock className="absolute left-3 w-4 h-4 text-zinc-500" />
                <input
                  {...register('password')}
                  type="password"
                  disabled={isSubmitting}
                  className="w-full bg-black/50 border border-white/5 focus:border-purple-500/50 rounded-xl py-2.5 pl-10 pr-4 text-white placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-purple-500/50 text-sm"
                  placeholder="Mínimo 8 caracteres"
                />
              </div>
              {errors.password && <p className="text-red-400 text-xs mt-1 ml-1">{errors.password.message}</p>}
            </div>

            <div className="space-y-1 relative">
              <label className="text-xs font-semibold text-zinc-400 uppercase tracking-wider ml-1">Teléfono</label>
              <div className="relative flex items-center">
                <Phone className="absolute left-3 w-4 h-4 text-zinc-500" />
                <input
                  {...register('phone')}
                  type="tel"
                  disabled={isSubmitting}
                  className="w-full bg-black/50 border border-white/5 focus:border-purple-500/50 rounded-xl py-2.5 pl-10 pr-4 text-white placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-purple-500/50 text-sm"
                  placeholder="Ej. +34 600..."
                />
              </div>
              {errors.phone && <p className="text-red-400 text-xs mt-1 ml-1">{errors.phone.message}</p>}
            </div>
          </div>

          <div className="pt-2">
            <LegalConsentCheckboxes
              compact
              acceptBetaTermsAndDpa={acceptBetaTermsAndDpa}
              acceptAntiHermesDisclaimer={acceptAntiHermesDisclaimer}
              onChangeBetaTermsAndDpa={(checked) =>
                setValue('accept_beta_terms_and_dpa', checked, { shouldValidate: true })
              }
              onChangeAntiHermesDisclaimer={(checked) =>
                setValue('accept_anti_hermes_disclaimer', checked, { shouldValidate: true })
              }
              disabled={isSubmitting}
              betaTermsError={errors.accept_beta_terms_and_dpa?.message}
              antiHermesError={errors.accept_anti_hermes_disclaimer?.message}
            />
          </div>

          <button
            type="submit"
            disabled={isSubmitting || !acceptBetaTermsAndDpa || !acceptAntiHermesDisclaimer}
            className="w-full mt-6 bg-purple-600 hover:bg-purple-500 text-white font-medium py-3 px-4 rounded-xl transition-all duration-200 flex items-center justify-center gap-2 border border-purple-500/50 shadow-[0_0_20px_rgba(147,51,234,0.3)] disabled:opacity-50 disabled:cursor-not-allowed group"
          >
            {isSubmitting ? (
              <Loader2 className="w-5 h-5 animate-spin" />
            ) : (
              <>
                Confirmar Registro
                <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition-transform" />
              </>
            )}
          </button>
        </form>

        <p className="mt-5 text-center text-[11px] text-zinc-500 leading-relaxed">
          Al registrarte o continuar con Google, aceptas nuestros{' '}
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

        <div className="mt-4 text-center text-sm text-zinc-500">
          ¿Ya tienes cuenta?{' '}
          <Link href="/login" className="text-purple-400 hover:text-purple-300 transition-colors font-medium">
            Entrar al sistema
          </Link>
        </div>
      </div>
    </div>
  );
}
