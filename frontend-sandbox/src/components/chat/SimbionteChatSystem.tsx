'use client';

import React, { useSyncExternalStore } from 'react';
import { ChatTriggerOrb } from './ChatTriggerOrb';
import { SimbionteChatDrawer } from './SimbionteChatDrawer';

const emptySubscribe = () => () => {};

export const SimbionteChatSystem: React.FC = () => {
  const isMounted = useSyncExternalStore(
    emptySubscribe,
    () => true,
    () => false
  );

  if (!isMounted) return null;

  return (
    <>
      <ChatTriggerOrb />
      <SimbionteChatDrawer />
    </>
  );
};

export default SimbionteChatSystem;
