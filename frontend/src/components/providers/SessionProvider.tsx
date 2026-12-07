"use client";

import { useIdleTimeout } from "@/hooks/useIdleTimeout";

export function SessionProvider({ children }: { children: React.ReactNode }) {
  useIdleTimeout();
  return <>{children}</>;
}
