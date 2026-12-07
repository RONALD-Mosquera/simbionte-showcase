'use client';

import React, { useEffect, useState } from 'react';
import { CheckCircle2, AlertTriangle, Info, X } from 'lucide-react';
import { subscribeAdminToast, type AdminToastMessage } from '@/lib/toast';

export function AdminToastHost() {
  const [items, setItems] = useState<AdminToastMessage[]>([]);

  useEffect(() => {
    const timers: ReturnType<typeof setTimeout>[] = [];
    const unsubscribe = subscribeAdminToast((item) => {
      setItems((prev) => [...prev.slice(-3), item]);
      const timer = setTimeout(() => {
        setItems((prev) => prev.filter((x) => x.id !== item.id));
      }, 4200);
      timers.push(timer);
    });
    return () => {
      unsubscribe();
      timers.forEach((t) => clearTimeout(t));
    };
  }, []);

  if (items.length === 0) return null;

  return (
    <div className="fixed bottom-4 right-4 z-[120] flex flex-col gap-2 max-w-sm w-full pointer-events-none px-4 sm:px-0">
      {items.map((item) => {
        const styleClass =
          item.type === 'success'
            ? 'border-emerald-500/40 bg-[#0b1711] text-emerald-200'
            : item.type === 'error'
              ? 'border-red-500/40 bg-[#180b0b] text-red-200'
              : 'border-yellow-500/40 bg-[#15130a] text-yellow-200';
        const Icon =
          item.type === 'success' ? CheckCircle2 : item.type === 'error' ? AlertTriangle : Info;

        return (
          <div
            key={item.id}
            role="status"
            className={`pointer-events-auto flex items-start justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium shadow-2xl ${styleClass}`}
          >
            <div className="flex items-start gap-2.5">
              <Icon className="h-4 w-4 shrink-0 mt-0.5" />
              <span className="leading-relaxed">{item.message}</span>
            </div>
            <button
              type="button"
              aria-label="Cerrar aviso"
              onClick={() => setItems((prev) => prev.filter((x) => x.id !== item.id))}
              className="text-current opacity-60 hover:opacity-100"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
