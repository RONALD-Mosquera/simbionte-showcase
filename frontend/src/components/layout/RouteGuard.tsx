'use client';

import { useEffect, useSyncExternalStore } from 'react';
import { useRouter, usePathname } from 'next/navigation';
import { useAuthStore } from '@/stores/authStore';
import { LegalConsentModal } from '@/components/legal/LegalConsentModal';
import {
  getPostAuthRoute,
  isAdvisorPortalPath,
  isAuthOrCallbackPath,
  isBankingCallbackPath,
  isBaselineOnboardingPath,
  isOnboardingPath,
  isPublicAuthPath,
  isUserProOrAdmin,
  needsOwnerOnboarding,
} from '@/lib/authRouting';

const emptySubscribe = () => () => {};

export function RouteGuard({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const { accessToken, user, _hasHydrated, logout } = useAuthStore();
  const mounted = useSyncExternalStore(emptySubscribe, () => true, () => false);

  const callbackPath = Boolean(pathname?.startsWith('/api/auth'));
  const bankingCallbackPath = isBankingCallbackPath(pathname);
  const onboardingPath = isOnboardingPath(pathname);
  const baselineOnboardingPath = isBaselineOnboardingPath(pathname);
  const advisorPortalPath = isAdvisorPortalPath(pathname);
  const publicAuthPath = isPublicAuthPath(pathname);
  const authOrCallbackPath = isAuthOrCallbackPath(pathname);
  const pricingPath = Boolean(pathname?.startsWith('/pricing'));

  const proOrAdmin = isUserProOrAdmin(user);
  const mustOnboard = needsOwnerOnboarding(user);

  const authorized =
    publicAuthPath ||
    advisorPortalPath ||
    Boolean(
      accessToken &&
        user &&
        (bankingCallbackPath ||
          (!(baselineOnboardingPath && user.role === 'STAFF') &&
            (onboardingPath
              ? mustOnboard
              : !mustOnboard && (proOrAdmin || pricingPath))))
    );

  useEffect(() => {
    if (typeof window === 'undefined' || !_hasHydrated) return;

    if (!callbackPath && !advisorPortalPath) {
      if (!accessToken) {
        if (!publicAuthPath) {
          router.replace('/login');
        }
      } else if (!user) {
        logout();
        if (!publicAuthPath) {
          router.replace('/login');
        }
      } else if (!bankingCallbackPath) {
        const targetRoute = getPostAuthRoute(user);

        if (publicAuthPath) {
          router.replace(targetRoute);
        } else if (mustOnboard && !onboardingPath) {
          router.replace('/register/onboarding');
        } else if (!mustOnboard && onboardingPath) {
          router.replace(targetRoute);
        } else if (!mustOnboard && !proOrAdmin && !pricingPath) {
          router.replace('/pricing');
        } else if (baselineOnboardingPath && user.role === 'STAFF') {
          router.replace('/');
        }
      }
    }

    const handleUnauthorized = () => {
      if (!isAuthOrCallbackPath(pathname) && !isAdvisorPortalPath(pathname)) {
        router.replace('/login');
      }
    };

    window.addEventListener('auth:unauthorized', handleUnauthorized);

    return () => {
      window.removeEventListener('auth:unauthorized', handleUnauthorized);
    };
  }, [
    pathname,
    router,
    accessToken,
    user,
    _hasHydrated,
    logout,
    callbackPath,
    bankingCallbackPath,
    advisorPortalPath,
    publicAuthPath,
    onboardingPath,
    baselineOnboardingPath,
    pricingPath,
    proOrAdmin,
    mustOnboard,
  ]);

  // Si no ha montado o no se ha hidratado, mostrar spinner solo fuera de rutas de auth/onboarding/callback/advisor
  if (!mounted || !_hasHydrated) {
    if (advisorPortalPath) {
      return <>{children}</>;
    }
    if (!authOrCallbackPath) {
      return (
        <div className="h-screen w-full flex flex-col items-center justify-center bg-[#0a0a0a] relative overflow-hidden">
          <div className="absolute inset-0 bg-primary/5 blur-[100px] rounded-full" />
          <div className="relative z-10 flex flex-col items-center gap-6">
            <div className="relative flex items-center justify-center">
              <div className="w-16 h-16 rounded-full border-4 border-white/5" />
              <div className="absolute w-16 h-16 rounded-full border-4 border-transparent border-t-primary border-r-primary animate-spin shadow-neon-purple" />
            </div>
            <div className="space-y-2 text-center">
              <p className="text-lg font-bold bg-gradient-to-r from-primary to-purple-500 bg-clip-text text-transparent animate-pulse">
                Simbionte OS
              </p>
              <p className="text-xs text-muted-foreground font-mono uppercase tracking-widest">
                Inicializando Módulo
              </p>
            </div>
          </div>
        </div>
      );
    }
    return null;
  }

  if (!authorized && typeof window !== 'undefined') {
    if (!authOrCallbackPath && !advisorPortalPath) {
      return (
        <div className="h-screen w-full flex flex-col items-center justify-center bg-[#0a0a0a] relative overflow-hidden">
          <div className="absolute inset-0 bg-primary/5 blur-[100px] rounded-full" />
          <div className="relative z-10 flex flex-col items-center gap-6">
            <div className="relative flex items-center justify-center">
              <div className="w-16 h-16 rounded-full border-4 border-white/5" />
              <div className="absolute w-16 h-16 rounded-full border-4 border-transparent border-t-primary border-r-primary animate-spin shadow-neon-purple" />
            </div>
            <div className="space-y-2 text-center">
              <p className="text-lg font-bold bg-gradient-to-r from-primary to-purple-500 bg-clip-text text-transparent animate-pulse">
                Simbionte OS
              </p>
              <p className="text-xs text-muted-foreground font-mono uppercase tracking-widest">
                Autenticando Sesión
              </p>
            </div>
          </div>
        </div>
      );
    }
    return null;
  }

  const needsLegalConsent = Boolean(
    accessToken &&
      user &&
      !callbackPath &&
      !bankingCallbackPath &&
      !onboardingPath &&
      !advisorPortalPath &&
      !publicAuthPath &&
      user.legal_accepted === false
  );

  return (
    <>
      {children}
      {needsLegalConsent && <LegalConsentModal />}
    </>
  );
}
