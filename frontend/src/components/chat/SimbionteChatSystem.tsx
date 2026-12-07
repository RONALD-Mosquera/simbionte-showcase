'use client';

import React, { useSyncExternalStore } from 'react';
import { ChatTriggerOrb } from './ChatTriggerOrb';
import { SimbionteChatDrawer } from './SimbionteChatDrawer';
import { useAuthStore } from '@/stores/authStore';
import { resolveFeatureFlags } from '@/lib/featureFlags';

const emptySubscribe = () => () => {};

export const SimbionteChatSystem: React.FC = () => {
  const user = useAuthStore((state) => state.user);
  const { cfoChat } = resolveFeatureFlags(user);
  const isMounted = useSyncExternalStore(
    emptySubscribe,
    () => true,
    () => false
  );

  if (!isMounted || !cfoChat) return null;

  return (
    <>
      <ChatTriggerOrb />
      <SimbionteChatDrawer />
    </>
  );
};

export default SimbionteChatSystem;
