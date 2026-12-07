"use client";

import { Toaster } from "sonner";

export function ToastProvider() {
  return (
    <Toaster 
      theme="dark"
      position="top-right"
      toastOptions={{
        classNames: {
          toast: 'bg-zinc-950 border border-zinc-800/50 text-zinc-100 backdrop-blur-md shadow-2xl',
          title: 'text-sm font-semibold',
          description: 'text-xs text-zinc-400',
          success: 'border-emerald-500/30 text-emerald-400',
          error: 'border-red-500/30 text-rose-500',
        }
      }}
    />
  );
}
