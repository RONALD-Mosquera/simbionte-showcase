'use client';

import React from 'react';
import { usePwaOnboarding } from '@/hooks/usePwaOnboarding';
import { PwaInstallSheet } from './PwaInstallSheet';
import { NotificationOptInModal } from './NotificationOptInModal';

export function PwaOrchestrator() {
  const { 
    showInstallPrompt, 
    showNotificationPrompt, 
    promptInstall, 
    markInstallPromptShown,
    markNotificationPromptShown 
  } = usePwaOnboarding();

  return (
    <>
      <PwaInstallSheet 
        isVisible={showInstallPrompt} 
        onInstall={promptInstall} 
        onClose={markInstallPromptShown} 
      />
      
      {/* El NotificationOptInModal heredará su prop isVisible del orchestrator 
          para que no colisionen */}
      <NotificationOptInModal 
        isVisible={showNotificationPrompt && !showInstallPrompt} 
        onClose={markNotificationPromptShown} 
      />
    </>
  );
}
