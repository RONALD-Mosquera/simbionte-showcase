import React from 'react';
import { Loader2 } from 'lucide-react';

export const SuspenseLoader: React.FC = () => {
  return (
    <div className="flex flex-col items-center justify-center min-h-[200px] w-full gap-3 animate-in fade-in duration-500">
      <Loader2 className="h-10 w-10 text-primary animate-spin" />
      <p className="text-sm font-medium text-muted-foreground">Cargando...</p>
    </div>
  );
};

export default SuspenseLoader;
