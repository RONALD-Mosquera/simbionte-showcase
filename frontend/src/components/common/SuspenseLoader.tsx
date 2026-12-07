import React from 'react';
import { Skeleton } from '@/components/ui';

export const SuspenseLoader: React.FC = () => {
  return (
    <div
      role="status"
      aria-busy="true"
      className="space-y-6 w-full animate-in fade-in duration-300"
    >
      <div className="flex items-center gap-4">
        <Skeleton variant="circular" className="w-10 h-10" />
        <div className="space-y-1.5 flex-1 max-w-sm">
          <Skeleton className="w-48 h-6 rounded" />
          <Skeleton className="w-64 h-3 rounded opacity-60" />
        </div>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <Skeleton className="h-[220px] rounded-2xl md:col-span-2" />
        <Skeleton className="h-[220px] rounded-2xl md:col-span-1" />
      </div>
      <span className="sr-only">Cargando interfaz...</span>
    </div>
  );
};

export default SuspenseLoader;
