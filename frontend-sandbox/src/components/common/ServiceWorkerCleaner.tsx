'use client';

import { useEffect } from 'react';

/**
 * ServiceWorkerCleaner: Client-side safeguard that ensures any legacy service workers
 * and cached assets from previous PWA installations are forcefully purged.
 */
export function ServiceWorkerCleaner() {
  useEffect(() => {
    if (typeof window !== 'undefined' && 'serviceWorker' in navigator) {
      navigator.serviceWorker.getRegistrations().then((registrations) => {
        for (const reg of registrations) {
          reg.unregister();
        }
      });

      if ('caches' in window) {
        caches.keys().then((keys) => {
          keys.forEach((key) => caches.delete(key));
        });
      }
    }
  }, []);

  return null;
}
