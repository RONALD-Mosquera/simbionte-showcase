import {
  LoginFormValues,
  RegisterFormValues,
  AuthResponse,
  WebAuthnAuthResponse,
  WebAuthnCredentialItem,
  User,
} from '../types';
import { BASE_URL, authorizedFetch, type AuthorizedFetchOptions } from '@/services/api';

const NETWORK_ERROR_MESSAGE =
  'No se pudo conectar con el servidor de Simbionte. Verifica tu conexión o el estado del servidor.';

async function executeAuthFetch(url: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(url, init);
  } catch {
    throw new Error(NETWORK_ERROR_MESSAGE);
  }
}

async function executeAuthorizedAuthFetch(
  input: string,
  init?: RequestInit,
  options?: AuthorizedFetchOptions
): Promise<Response> {
  try {
    return await authorizedFetch(input, init, options);
  } catch {
    throw new Error(NETWORK_ERROR_MESSAGE);
  }
}

async function parseJsonObject(response: Response): Promise<Record<string, unknown>> {
  try {
    const parsed: unknown = await response.json();
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      return parsed as Record<string, unknown>;
    }
  } catch {
    // Respuesta HTML, vacía o JSON inválido (p. ej. 502/503 de gateway)
  }
  return {};
}

function isSafeServerText(text: string, isServerError: boolean): boolean {
  if (!text) return false;
  if (isServerError && (text.startsWith('<') || text.length > 300)) {
    return false;
  }
  return true;
}

function resolveServerErrorMessage(
  response: Response,
  data: Record<string, unknown>,
  fallbackMessage: string
): string {
  const isServerError = response.status >= 500;
  const detail = typeof data.detail === 'string' ? data.detail.trim() : '';
  const error = typeof data.error === 'string' ? data.error.trim() : '';
  if (isSafeServerText(detail, isServerError)) return detail;
  if (isSafeServerText(error, isServerError)) return error;

  const nonFieldErrors = Array.isArray(data.non_field_errors) ? data.non_field_errors : null;
  if (nonFieldErrors && typeof nonFieldErrors[0] === 'string') {
    const firstNonFieldError = nonFieldErrors[0].trim();
    if (isSafeServerText(firstNonFieldError, isServerError)) {
      return firstNonFieldError;
    }
  }

  const errorsList = Array.isArray(data.errors) ? data.errors : null;
  if (errorsList && typeof errorsList[0] === 'string') {
    const firstListError = errorsList[0].trim();
    if (isSafeServerText(firstListError, isServerError)) {
      return firstListError;
    }
  }

  if (isServerError) {
    return `Error temporal del servidor (HTTP ${response.status}). Inténtalo de nuevo.`;
  }
  return fallbackMessage;
}

export const authApi = {
  login: async (credentials: LoginFormValues): Promise<AuthResponse> => {
    const response = await executeAuthFetch(`${BASE_URL}/api/v1/auth/login/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(credentials),
    });

    if (!response.ok) {
      if (response.status >= 500 || response.status === 429) {
        const data = await parseJsonObject(response);
        const fallbackMessage =
          response.status === 429
            ? 'Demasiados intentos de inicio de sesión. Inténtalo de nuevo en unos momentos.'
            : 'Credenciales inválidas';
        throw new Error(resolveServerErrorMessage(response, data, fallbackMessage));
      }
      throw new Error('Credenciales inválidas');
    }

    return response.json();
  },

  register: async (data: RegisterFormValues): Promise<Record<string, unknown>> => {
    const response = await executeAuthFetch(`${BASE_URL}/api/v1/auth/register/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });

    if (!response.ok) {
      const errorData = await parseJsonObject(response);
      if (errorData.username) throw new Error('El nombre de usuario ya está en uso.');
      if (errorData.email) throw new Error('Este correo electrónico ya está registrado.');
      throw new Error(
        resolveServerErrorMessage(response, errorData, 'Error en el registro. Revisa los datos.')
      );
    }

    return response.json();
  },

  getProfile: async (token?: string): Promise<User> => {
    const response = await executeAuthorizedAuthFetch(
      `${BASE_URL}/api/v1/auth/me/`,
      { method: 'GET' },
      { tokenOverride: token }
    );

    if (!response.ok) {
      const errorData = await parseJsonObject(response);
      throw new Error(resolveServerErrorMessage(response, errorData, 'Error al obtener perfil'));
    }

    return response.json();
  },

  // ─── WebAuthn (Passkeys) Endpoints ──────────────────────────────────────────

  getWebAuthnAuthOptions: async (email: string) => {
    const response = await executeAuthFetch(`${BASE_URL}/api/v1/auth/webauthn/auth/generate/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email }),
    });

    if (!response.ok) {
      const data = await parseJsonObject(response);
      throw new Error(
        resolveServerErrorMessage(
          response,
          data,
          'Error al generar opciones de autenticación biométrica'
        )
      );
    }
    return response.json();
  },

  verifyWebAuthnAuth: async (payload: { email: string; [key: string]: unknown }): Promise<WebAuthnAuthResponse> => {
    const response = await executeAuthFetch(`${BASE_URL}/api/v1/auth/webauthn/auth/verify/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    if (!response.ok) {
      const data = await parseJsonObject(response);
      throw new Error(
        resolveServerErrorMessage(response, data, 'Error al verificar credencial biométrica')
      );
    }
    return response.json() as Promise<WebAuthnAuthResponse>;
  },

  getWebAuthnRegOptions: async (token?: string) => {
    const response = await executeAuthorizedAuthFetch(
      `${BASE_URL}/api/v1/auth/webauthn/register/generate/`,
      { method: 'GET' },
      { tokenOverride: token }
    );

    if (!response.ok) {
      const data = await parseJsonObject(response);
      throw new Error(
        resolveServerErrorMessage(response, data, 'Error al preparar registro biométrico')
      );
    }
    return response.json();
  },

  verifyWebAuthnReg: async (token: string | undefined, credential: unknown) => {
    const response = await executeAuthorizedAuthFetch(
      `${BASE_URL}/api/v1/auth/webauthn/register/verify/`,
      {
        method: 'POST',
        body: JSON.stringify(credential),
      },
      { tokenOverride: token }
    );

    if (!response.ok) {
      const data = await parseJsonObject(response);
      throw new Error(
        resolveServerErrorMessage(response, data, 'Error al validar registro biométrico')
      );
    }
    return response.json();
  },

  getWebAuthnCredentials: async (token?: string): Promise<WebAuthnCredentialItem[]> => {
    const response = await executeAuthorizedAuthFetch(
      `${BASE_URL}/api/v1/auth/webauthn/credentials/`,
      { method: 'GET' },
      { tokenOverride: token }
    );

    if (!response.ok) {
      return [];
    }
    return response.json();
  },

  deleteWebAuthnCredential: async (token: string | undefined, id: number) => {
    const response = await executeAuthorizedAuthFetch(
      `${BASE_URL}/api/v1/auth/webauthn/credentials/${id}/`,
      { method: 'DELETE' },
      { tokenOverride: token }
    );

    if (!response.ok) {
      const data = await parseJsonObject(response);
      throw new Error(
        resolveServerErrorMessage(response, data, 'Error al eliminar credencial biométrica')
      );
    }
    if (response.status === 204) {
      return { status: 'deleted' };
    }
    return response.json().catch(() => ({ status: 'deleted' }));
  },

  // ─── Google Social Login Endpoint ───────────────────────────────────────────

  loginWithGoogle: async (payload: {
    access_token?: string;
    id_token?: string;
    code?: string;
    callback_url?: string;
  }): Promise<AuthResponse> => {
    const response = await executeAuthFetch(`${BASE_URL}/api/v1/auth/social/google/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    if (!response.ok) {
      const data = await parseJsonObject(response);
      throw new Error(
        resolveServerErrorMessage(response, data, 'Error al iniciar sesión con Google')
      );
    }
    return response.json() as Promise<AuthResponse>;
  },

  // ─── Onboarding / Completar datos de restaurante ────────────────────────────

  completeOnboarding: async (
    data: {
      restaurant_name: string;
      phone: string;
      tax_id?: string;
      accept_beta_terms_and_dpa?: boolean;
      accept_anti_hermes_disclaimer?: boolean;
    },
    token?: string
  ): Promise<{ status: string; message?: string; restaurant: Record<string, unknown>; user: User }> => {
    const response = await executeAuthorizedAuthFetch(
      `${BASE_URL}/api/v1/auth/onboarding/`,
      {
        method: 'POST',
        body: JSON.stringify(data),
      },
      { tokenOverride: token }
    );

    if (!response.ok) {
      const resData = await parseJsonObject(response);
      throw new Error(
        resolveServerErrorMessage(
          response,
          resData,
          'Error al completar los datos del restaurante.'
        )
      );
    }
    return response.json();
  },

  acceptLegalTerms: async (payload: {
    accept_beta_terms_and_dpa: boolean;
    accept_anti_hermes_disclaimer: boolean;
    version?: string;
  }): Promise<User> => {
    const response = await executeAuthorizedAuthFetch(`${BASE_URL}/api/v1/auth/accept-legal-terms/`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });

    if (!response.ok) {
      const resData = await parseJsonObject(response);
      throw new Error(
        resolveServerErrorMessage(
          response,
          resData,
          'No se pudo registrar la aceptación legal.'
        )
      );
    }
    return response.json() as Promise<User>;
  },
};
