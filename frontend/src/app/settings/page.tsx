'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { Loader2 } from 'lucide-react';

export default function SettingsPage() {
  const router = useRouter();

  useEffect(() => {
    router.replace('/config');
  }, [router]);

  return (
    <div className="min-h-[60vh] flex flex-col items-center justify-center gap-3 text-zinc-400">
      <Loader2 className="w-6 h-6 animate-spin text-primary" />
      <p className="text-sm">Redirigiendo a Configuraci&oacute;n...</p>
    </div>
  );
}
