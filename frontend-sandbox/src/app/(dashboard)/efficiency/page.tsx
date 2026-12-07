'use client';

import { StaffingChart } from '@/features/efficiency/components/StaffingChart';
import { ArrowLeft, Users, Zap } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useRouter } from 'next/navigation';

export default function EfficiencyPage() {
  const router = useRouter();

  return (
    <div className="container mx-auto p-4 md:p-6 space-y-8 max-w-6xl">
      {/* Header */}
      <div className="flex items-center gap-4">
        <Button 
          variant="ghost" 
          size="icon" 
          className="rounded-full"
          onClick={() => router.push('/demo')}
        >
          <ArrowLeft className="h-6 w-6" />
        </Button>
        <div>
          <h1 className="text-3xl font-bold tracking-tight bg-gradient-to-r from-blue-400 to-blue-200 bg-clip-text text-transparent">
            Eficiencia Operativa
          </h1>
          <p className="text-muted-foreground mt-1">
            Optimización de turnos y recursos (Smart Staffing).
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {/* Left Column: Stats */}
        <div className="md:col-span-1 space-y-4">
           <div className="p-6 rounded-xl bg-blue-500/10 border border-blue-500/20 flex flex-col gap-2">
              <div className="flex items-center gap-2 text-blue-400 font-semibold">
                 <Users size={20} /> Staff Actual
              </div>
              <span className="text-3xl font-bold">5</span>
              <span className="text-xs text-muted-foreground">Personas en turno</span>
           </div>
           
           <div className="p-6 rounded-xl bg-purple-500/10 border border-purple-500/20 flex flex-col gap-2">
              <div className="flex items-center gap-2 text-purple-400 font-semibold">
                 <Zap size={20} /> Venta/Hora
              </div>
              <span className="text-3xl font-bold">120€</span>
              <span className="text-xs text-muted-foreground">Por empleado (Objetivo: 150€)</span>
           </div>
        </div>

        {/* Right Column: Main Chart */}
        <div className="md:col-span-2">
           <StaffingChart />
        </div>
      </div>
    </div>
  );
}
