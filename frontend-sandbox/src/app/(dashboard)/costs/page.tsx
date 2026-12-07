'use client';

import { FoodCostGauge } from '@/features/costs/components/FoodCostGauge';
import { MenuMatrix } from '@/features/costs/components/MenuMatrix';
import { FOOD_COST_METRIC, MENU_ITEMS } from '@/features/costs/data';
import { ArrowLeft } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useRouter } from 'next/navigation';

export default function CostsPage() {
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
          <h1 className="text-3xl font-bold tracking-tight bg-gradient-to-r from-emerald-400 to-emerald-200 bg-clip-text text-transparent">
            Gestión de Costes
          </h1>
          <p className="text-muted-foreground mt-1">
            Optimiza tu materia prima y maximiza el margen de tu carta.
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {/* Left Column: KPI Gauge */}
        <div className="md:col-span-1 space-y-6">
           <FoodCostGauge metric={FOOD_COST_METRIC} />
           
           <div className="p-4 rounded-xl bg-muted/30 border border-white/5 space-y-2">
             <h4 className="font-semibold text-sm text-foreground">Insight IA</h4>
             <p className="text-sm text-muted-foreground">
               Tu coste de materia prima ha subido un <strong>1.2%</strong> debido al aumento en el precio del aceite. Considera revisar los precios de los fritos.
             </p>
           </div>
        </div>

        {/* Right Column: Menu Matrix */}
        <div className="md:col-span-2">
           <MenuMatrix items={MENU_ITEMS} />
        </div>
      </div>
    </div>
  );
}
