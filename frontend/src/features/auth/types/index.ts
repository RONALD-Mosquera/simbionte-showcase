import { z } from 'zod';

export const LoginFormSchema = z.object({
  email: z.string().email('Introduce un email válido'),
  password: z.string().min(1, 'La contraseña es obligatoria'),
});

export type LoginFormValues = z.infer<typeof LoginFormSchema>;

export const RegisterFormSchema = z.object({
  email: z.string().email('Email inválido'),
  password: z.string().min(8, 'La contraseña debe tener al menos 8 caracteres'),
  phone: z.string().min(6, 'El teléfono es obligatorio'),
  restaurant_name: z.string().min(1, 'El nombre del restaurante es obligatorio'),
  first_name: z.string().min(1, 'El nombre es obligatorio'),
  last_name: z.string().min(1, 'Los apellidos son obligatorios'),
  accept_beta_terms_and_dpa: z
    .boolean()
    .refine((val) => val === true, 'Debes aceptar los Términos Beta y el DPA RGPD'),
  accept_anti_hermes_disclaimer: z
    .boolean()
    .refine((val) => val === true, 'Debes confirmar el deslinde Anti-HERMES / Veri*Factu'),
});

export type RegisterFormValues = z.infer<typeof RegisterFormSchema>;

export type HistoricalOnboardingStatus = 'PENDING' | 'SKIPPED' | 'COMPLETED';

export interface RestaurantSummary {
  id: number;
  name: string;
  tax_id?: string | null;
  city?: string | null;
  country?: string | null;
  is_pro?: boolean;
  subscription_plan?: string;
  current_invoice_count?: number;
  is_over_invoice_limit?: boolean;
  historical_onboarding_status?: HistoricalOnboardingStatus;
  created_at?: string;
}

export interface FeatureFlagsMap {
  open_banking?: boolean;
  pos_integration?: boolean;
  billing_checkout?: boolean;
  cfo_chat?: boolean;
}

export interface User {
  id?: number;
  email?: string;
  first_name?: string;
  last_name?: string;
  full_name?: string;
  role?: string;
  is_pro?: boolean;
  has_paid_subscription?: boolean;
  is_staff?: boolean;
  is_superuser?: boolean;
  subscription_plan?: string;
  subscription_status?: string;
  trial_ends_at?: string | null;
  beta_expires_at?: string | null;
  beta_monthly_invoice_limit?: number | null;
  subscription_renews_at?: string | null;
  assigned_sales_rep_code?: string;
  phone?: string | null;
  access_source?: string;
  date_joined?: string;
  legal_accepted?: boolean;
  legal_terms_version?: string;
  restaurant_id?: number | null;
  restaurant?: RestaurantSummary | null;
  features?: FeatureFlagsMap;
}

export interface AuthResponse {
  access: string;
  refresh: string;
  user?: User;
}

export interface WebAuthnCredentialItem {
  id: number;
  credential_id: string;
  created_at: string;
}

export interface WebAuthnAuthResponse extends AuthResponse {
  user: User;
}

