'use client';

export async function subscribeUserToPush() {
  if (!('serviceWorker' in navigator)) {
    throw { code: 'UNSUPPORTED', message: 'Service Worker no soportado en este navegador' };
  }

  // Detect insecure context for local dev properly
  if (!window.isSecureContext) {
    throw { code: 'INSECURE_CONTEXT', message: 'Notificaciones requieren HTTPS o red segura.' };
  }

  if (!('PushManager' in window)) {
    throw { code: 'UNSUPPORTED', message: 'Push API no soportada en este navegador' };
  }

  if (typeof Notification !== 'undefined' && Notification.permission === 'denied') {
    throw { code: 'PERMISSION_DENIED', message: 'Permiso de notificaciones denegado por el usuario.' };
  }

  throw {
    code: 'NOT_ENABLED',
    message: 'Las notificaciones Web Push en tiempo real aún no están habilitadas en el servidor.',
  };
}
