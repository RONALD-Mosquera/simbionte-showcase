'use client';

import { useState, useEffect, useSyncExternalStore } from 'react';

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
}

interface PwaOnboardingState {
  isPwaInstalled: boolean;
  notificationsDenied: boolean;
  deferredPrompt: BeforeInstallPromptEvent | null;
  showInstallPrompt: boolean;
  showNotificationPrompt: boolean;
  markInstallPromptShown: () => void;
  markNotificationPromptShown: () => void;
  promptInstall: () => Promise<void>;
}

const subscribePwa = (callback: () => void) => {
  if (typeof window === 'undefined') return () => {};
  const mql = window.matchMedia('(display-mode: standalone)');
  mql.addEventListener('change', callback);
  return () => mql.removeEventListener('change', callback);
};

const getPwaSnapshot = () => {
  if (typeof window === 'undefined') return false;
  return window.matchMedia('(display-mode: standalone)').matches || 
         Boolean((window.navigator as unknown as { standalone?: boolean }).standalone) || 
         document.referrer.includes('android-app://') ||
         localStorage.getItem('pwa_installed') === 'true';
};

const subscribeNotifications = () => () => {};

const getNotificationsSnapshot = () => {
  if (typeof window === 'undefined' || !('Notification' in window)) return false;
  return Notification.permission === 'denied';
};

export function usePwaOnboarding(): PwaOnboardingState {
  const isPwaInstalled = useSyncExternalStore(subscribePwa, getPwaSnapshot, () => false);
  const notificationsDenied = useSyncExternalStore(subscribeNotifications, getNotificationsSnapshot, () => false);
  const [deferredPrompt, setDeferredPrompt] = useState<BeforeInstallPromptEvent | null>(null);
  const [showInstallPrompt, setShowInstallPrompt] = useState(false);
  const [showNotificationPrompt, setShowNotificationPrompt] = useState(false);

  useEffect(() => {
    if (typeof window === 'undefined') return;

    // Version-based reset: if the user has stale state from before v2, clear it
    const CURRENT_VERSION = 'v2';
    const storedVersion = localStorage.getItem('pwa_onboarding_version');
    if (storedVersion !== CURRENT_VERSION) {
      localStorage.setItem('pwa_onboarding_version', CURRENT_VERSION);
      // Reset visit counter and prompt flags so old thresholds don't fire
      localStorage.removeItem('dashboard_visits');
      localStorage.removeItem('notification_prompted');
      localStorage.removeItem('last_notif_prompt_date');
      localStorage.removeItem('pwa_prompt_active');
    }

    if (isPwaInstalled) {
      localStorage.setItem('pwa_installed', 'true');
    }

    if (notificationsDenied) {
      localStorage.setItem('notifications_permission_denied', 'true');
    }

    const checkAndShowInstallPrompt = () => {
      const isInstalled = localStorage.getItem('pwa_installed') === 'true';
      if (isInstalled) return;

      const lastPrompt = localStorage.getItem('last_pwa_prompt_date');
      const visits = parseInt(localStorage.getItem('dashboard_visits') || '0', 10);
      
      let shouldShow = false;
      if (!lastPrompt) {
        // Show if it's the second visit or beyond
        shouldShow = visits >= 1; 
      } else {
        const daysSincePrompt = (Date.now() - parseInt(lastPrompt, 10)) / (1000 * 60 * 60 * 24);
        shouldShow = daysSincePrompt > 7 || (visits > 0 && visits % 10 === 0);
      }

      if (shouldShow) {
        setShowInstallPrompt(true);
      }
    };

    const checkOrchestration = () => {
      // We update visits
      const visits = parseInt(localStorage.getItem('dashboard_visits') || '0', 10) + 1;
      localStorage.setItem('dashboard_visits', visits.toString());

      const notifPrompted = localStorage.getItem('notification_prompted') === 'true';
      const notifDenied = localStorage.getItem('notifications_permission_denied') === 'true';
      
      // Guard: if already prompted once, don't show again for 30 days
      if (notifPrompted && !notifDenied) return;
      
      const lastNotifPrompt = localStorage.getItem('last_notif_prompt_date');
      const daysSinceNotif = lastNotifPrompt ? (Date.now() - parseInt(lastNotifPrompt, 10)) / (1000 * 60 * 60 * 24) : 999;

      // Only show after denied+30 days OR never prompted AND enough visits (5+)
      const shouldShowNotif = (!notifPrompted && visits >= 5) || (notifDenied && daysSinceNotif > 30);

      if (shouldShowNotif) {
          // Wait 1.5s so the PWA modal (if triggered) gets visual priority
          setTimeout(() => {
             const pwaIsBeingShown = localStorage.getItem('pwa_prompt_active') === 'true';
             // Re-read storage inside timeout to avoid stale closure values
             const notifAlreadyPrompted = localStorage.getItem('notification_prompted') === 'true';
             if (!pwaIsBeingShown && !notifAlreadyPrompted) {
                 setShowNotificationPrompt(true);
             }
          }, 1500);
      }
    };

    // Listen for install prompt
    const handleBeforeInstallPrompt = (e: Event) => {
      e.preventDefault();
      setDeferredPrompt(e as BeforeInstallPromptEvent);
      checkAndShowInstallPrompt();
    };

    window.addEventListener('beforeinstallprompt', handleBeforeInstallPrompt);

    // Initial check to orchestrate prompts
    checkOrchestration();

    return () => {
      window.removeEventListener('beforeinstallprompt', handleBeforeInstallPrompt);
    };
  }, [isPwaInstalled, notificationsDenied]);

  const promptInstall = async () => {
    if (!deferredPrompt) return;
    deferredPrompt.prompt();
    const { outcome } = await deferredPrompt.userChoice;
    
    setDeferredPrompt(null);
    setShowInstallPrompt(false);
    
    if (outcome === 'accepted') {
      localStorage.setItem('pwa_installed', 'true');
    }
    
    // Una vez actuamos sobre el PWA, disparamos Notificaciones si procede
    localStorage.removeItem('pwa_prompt_active');
    setTimeout(() => {
      const notifPrompted = localStorage.getItem('notification_prompted') === 'true';
      if (!notifPrompted) {
        setShowNotificationPrompt(true);
      }
    }, 1000);
  };

  const markInstallPromptShown = () => {
    localStorage.setItem('last_pwa_prompt_date', Date.now().toString());
    localStorage.removeItem('pwa_prompt_active');
    setShowInstallPrompt(false);
    
    // Secuencial: mostrar notificaciones tras rechazar PWA
    setTimeout(() => {
      const notifPrompted = localStorage.getItem('notification_prompted') === 'true';
      if (!notifPrompted) setShowNotificationPrompt(true);
    }, 1000);
  };

  const markNotificationPromptShown = () => {
    localStorage.setItem('notification_prompted', 'true');
    localStorage.setItem('last_notif_prompt_date', Date.now().toString());
    setShowNotificationPrompt(false);
  };

  // Sync PWA active state for orchestration
  useEffect(() => {
    if (showInstallPrompt) {
      localStorage.setItem('pwa_prompt_active', 'true');
    } else {
      localStorage.removeItem('pwa_prompt_active');
    }
  }, [showInstallPrompt]);

  return {
    isPwaInstalled,
    notificationsDenied,
    deferredPrompt,
    showInstallPrompt,
    showNotificationPrompt,
    markInstallPromptShown,
    markNotificationPromptShown,
    promptInstall
  };
}
