import {
  startAuthentication,
  startRegistration,
  browserSupportsWebAuthn,
  platformAuthenticatorIsAvailable,
} from '@simplewebauthn/browser';
import { authApi } from '../api/authApi';
import { WebAuthnAuthResponse } from '../types';
import { useAuthStore } from '@/stores/authStore';

export const webauthnService = {
  /**
   * Comprueba si el navegador y el hardware soportan WebAuthn / Passkeys
   */
  isSupported: async (): Promise<boolean> => {
    if (typeof window === 'undefined') return false;
    const supports = browserSupportsWebAuthn();
    if (!supports) return false;
    try {
      return await platformAuthenticatorIsAvailable();
    } catch {
      return true;
    }
  },

  /**
   * Inicia el flujo de login biométrico / passkey
   */
  loginWithPasskey: async (email: string): Promise<WebAuthnAuthResponse> => {
    if (!email || !email.trim()) {
      throw new Error('Por favor, introduce tu correo electrónico para verificar tu Passkey.');
    }

    // 1. Solicitar el reto de autenticación al backend
    const options = await authApi.getWebAuthnAuthOptions(email.trim());

    // 2. Invocar el diálogo nativo del navegador/dispositivo (TouchID, FaceID, etc.)
    let authResponse;
    try {
      authResponse = await startAuthentication(options);
    } catch (err: unknown) {
      const errorMsg = err instanceof Error ? err.message : String(err);
      if (errorMsg.includes('NotAllowedError') || errorMsg.includes('cancelled') || errorMsg.includes('abort')) {
        throw new Error('Operación biométrica cancelada por el usuario.');
      }
      throw new Error(`Error en el sensor biométrico: ${errorMsg}`);
    }

    // 3. Enviar la aserción firmada al backend para validación y emisión de tokens
    const verifyResult = await authApi.verifyWebAuthnAuth({
      email: email.trim(),
      ...authResponse,
    });

    return verifyResult;
  },

  /**
   * Registra el dispositivo actual como nueva Passkey para el usuario autenticado
   */
  registerPasskey: async (token?: string): Promise<{ status: string; message?: string }> => {
    const activeToken = token || useAuthStore.getState().accessToken;
    if (!activeToken) {
      throw new Error('Debes estar autenticado para registrar una Passkey.');
    }

    // 1. Obtener opciones de registro desde Django
    const options = await authApi.getWebAuthnRegOptions(token);

    // 2. Despertar la creación de credencial en el chip del dispositivo
    let regResponse;
    try {
      regResponse = await startRegistration(options);
    } catch (err: unknown) {
      const errorMsg = err instanceof Error ? err.message : String(err);
      if (errorMsg.includes('NotAllowedError') || errorMsg.includes('cancelled') || errorMsg.includes('abort')) {
        throw new Error('Registro cancelado en el dispositivo.');
      }
      throw new Error(`No se pudo crear la credencial: ${errorMsg}`);
    }

    // 3. Enviar la clave pública generada al backend
    const verifyResult = await authApi.verifyWebAuthnReg(token, regResponse);
    return verifyResult;
  },
};
