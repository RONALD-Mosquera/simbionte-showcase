import type { User } from '@/features/auth/types';

export function isOnboardingPath(pathname?: string | null): boolean {
  return Boolean(pathname?.startsWith('/register/onboarding'));
}

export function isBaselineOnboardingPath(pathname?: string | null): boolean {
  return Boolean(pathname?.startsWith('/onboarding/baseline'));
}

export function isAdvisorPortalPath(pathname?: string | null): boolean {
  return Boolean(pathname?.startsWith('/advisor/'));
}

export function isBankingCallbackPath(pathname?: string | null): boolean {
  if (!pathname) return false;
  return (
    pathname === '/finance/banking/callback' ||
    pathname.startsWith('/finance/banking/callback/') ||
    pathname === '/banking/callback' ||
    pathname.startsWith('/banking/callback/')
  );
}

export function isAuthOrCallbackPath(pathname?: string | null): boolean {
  if (!pathname) return false;
  return (
    pathname.startsWith('/login') ||
    pathname.startsWith('/register') ||
    pathname.startsWith('/api/auth')
  );
}

export function isPublicAuthPath(pathname?: string | null): boolean {
  if (!pathname) return false;
  return (
    (pathname.startsWith('/login') ||
      pathname.startsWith('/register') ||
      pathname.startsWith('/api/auth')) &&
    !isOnboardingPath(pathname)
  );
}

export function isUserProOrAdmin(user?: User | null): boolean {
  return Boolean(
    user?.is_pro === true ||
      user?.role === 'ADMIN_SIMBIONTE' ||
      process.env.NEXT_PUBLIC_DEV_BYPASS_PRO === 'true'
  );
}

export function isSafeInternalRoute(route: unknown): route is string {
  if (typeof route !== 'string') return false;
  const trimmed = route.trim();
  if (!trimmed || !trimmed.startsWith('/') || trimmed.startsWith('//')) {
    return false;
  }
  if (/[\u0000-\u001F\u007F\\]/.test(trimmed) || trimmed.includes('://')) {
    return false;
  }
  return true;
}

export function needsOwnerOnboarding(user?: User | null): boolean {
  if (!user || user.role !== 'OWNER') return false;
  const hasRestaurant = Boolean(user.restaurant_id || user.restaurant);
  const hasPhone = Boolean(user.phone && user.phone.trim().length >= 5);
  const hasTaxId = Boolean(user.restaurant?.tax_id && user.restaurant.tax_id.trim().length > 0);
  return !hasRestaurant || !hasPhone || !hasTaxId;
}

export function needsBaselineOnboarding(user?: User | null): boolean {
  if (!user || user.role !== 'OWNER') return false;
  return user.restaurant?.historical_onboarding_status === 'PENDING';
}

export function getPostAuthRoute(user?: User | null, redirectParam?: string | null): string {
  if (!user) return '/login';
  if (needsOwnerOnboarding(user)) {
    return '/register/onboarding';
  }
  const trimmedRedirect = isSafeInternalRoute(redirectParam) ? redirectParam!.trim() : '';
  if (!isUserProOrAdmin(user)) {
    if (trimmedRedirect.startsWith('/pricing')) {
      return trimmedRedirect;
    }
    return '/pricing';
  }
  if (needsBaselineOnboarding(user) && !trimmedRedirect.startsWith('/onboarding/baseline')) {
    return '/onboarding/baseline';
  }
  if (trimmedRedirect) {
    return trimmedRedirect;
  }
  return '/';
}

export function createOAuthState(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}
