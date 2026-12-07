'use client';

import { AlertsList } from '@/features/alerts/components/AlertsList';
import { ArrowLeft } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useRouter } from 'next/navigation';

export default function AlertsPage() {
  const router = useRouter();

  return (
    <div className="container mx-auto py-2 sm:p-4 md:p-6 space-y-8 max-w-5xl">
      {/* Header with Back Button */}
      <div className="flex items-center gap-4">
        <Button 
          variant="ghost" 
          size="icon" 
          className="rounded-full"
          onClick={() => router.push('/')}
        >
          <ArrowLeft className="h-6 w-6" />
        </Button>
        <div>
          <h1 className="text-2xl md:text-3xl font-bold tracking-tight bg-gradient-to-r from-white to-white/60 bg-clip-text text-transparent">
            Centro de Alertas
          </h1>
          <p className="text-muted-foreground mt-1">
            Motor de decisiones prescriptivo para la salud financiera de tu negocio.
          </p>
        </div>
      </div>

      {/* Main Content */}
      <AlertsList />
    </div>
  );
}
