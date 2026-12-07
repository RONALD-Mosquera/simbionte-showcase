import type { User } from '@/features/auth/types';

export interface FeatureFlags {
  openBanking: boolean;
  posIntegration: boolean;
  billingCheckout: boolean;
  cfoChat: boolean;
}

const DAY_MS = 1000 * 60 * 60 * 24;

function resolveSingleFlag(envValue: string | undefined, serverValue?: boolean): boolean {
  if (envValue === 'false') return false;
  if (typeof serverValue === 'boolean') return serverValue;
  return envValue === 'true';
}

/**
 * Resuelve flags de activación gradual para Beta Cerrada.
 * En ausencia de flag explícito del servidor, arranca fail-closed (false) salvo override `true`.
 */
export function resolveFeatureFlags(user?: User | null): FeatureFlags {
  const server = user?.features;
  return {
    openBanking: resolveSingleFlag(process.env.NEXT_PUBLIC_FEATURE_OPEN_BANKING, server?.open_banking),
    posIntegration: resolveSingleFlag(process.env.NEXT_PUBLIC_FEATURE_POS, server?.pos_integration),
    billingCheckout: resolveSingleFlag(process.env.NEXT_PUBLIC_FEATURE_BILLING_CHECKOUT, server?.billing_checkout),
    cfoChat: resolveSingleFlag(process.env.NEXT_PUBLIC_FEATURE_CFO_CHAT, server?.cfo_chat),
  };
}

export function isBetaFounderUser(user?: User | null): boolean {
  return user?.subscription_status === 'BETA_FOUNDER';
}

export function computeBetaRemainingDays(betaExpiresAt?: string | null): number | null {
  if (!betaExpiresAt) return null;
  const endMs = Date.parse(betaExpiresAt);
  if (Number.isNaN(endMs)) return null;
  return Math.max(0, Math.ceil((endMs - Date.now()) / DAY_MS));
}
