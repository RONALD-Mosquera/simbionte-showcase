'use client';

import { useEffect } from 'react';
import { useAuthStore } from '@/stores/authStore';

/**
 * AuthHydrator: Silently intercepts URL fragments (#access_token=...)
 * to hydrate the Zustand store without blocking the UI.
 * Used in the Sandbox to allow background session transfer from the main App.
 */
export function AuthHydrator() {
  useEffect(() => {
    if (typeof window !== 'undefined' && window.location.hash) {
      const hash = window.location.hash.slice(1);
      const params = new URLSearchParams(hash);
      
      const access_token = params.get('access_token');
      const refresh_token = params.get('refresh_token');
      
      if (access_token && refresh_token) {
        // Silently update the store
        useAuthStore.getState().setAuth(access_token, refresh_token);
        
        // Clean URL fragment quietly to keep it professional
        window.history.replaceState(
          null, 
          document.title, 
          window.location.pathname + window.location.search
        );
      }
    }
  }, []);

  return null; // Invisible component
}
