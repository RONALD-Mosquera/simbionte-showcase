'use client';

import React, { Suspense } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { ArrowLeft, FileSpreadsheet } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { HistoricalBaselineWorkspace } from '@/features/finance/components/baseline/HistoricalBaselineWorkspace';

function BaselineWorkspaceWithParams() {
  const searchParams = useSearchParams();
  const initialTab = searchParams.get('tab');
  return <HistoricalBaselineWorkspace initialTab={initialTab} />;
}

export default function FinanceBaselinePage() {
  const router = useRouter();

  return (
    <div className="container mx-auto p-4 md:p-6 space-y-6 max-w-6xl pb-24">
      <header className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 md:gap-4">
          <Button
            variant="ghost"
            size="icon"
            className="rounded-full"
            onClick={() => router.push('/finance')}
          >
            <ArrowLeft className="h-5 w-5" />
          </Button>
          <div>
            <div className="flex items-center gap-2.5">
              <h1 className="text-xl md:text-3xl font-bold tracking-tight bg-gradient-to-r from-[#00FF66] to-emerald-200 bg-clip-text text-transparent">
                Histórico Manual (3 Meses)
              </h1>
              <span className="hidden sm:inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-white/5 border border-white/10 text-zinc-300">
                <FileSpreadsheet className="w-3.5 h-3.5 text-cyan-400" />
                Web + Excel .xlsx
              </span>
            </div>
            <p className="text-xs md:text-sm text-muted-foreground mt-0.5">
              Edita tus últimos 3 meses cerrados, importa tu plantilla de gestoría o recalcula tus KPIs Día 1.
            </p>
          </div>
        </div>
      </header>

      <Suspense fallback={<HistoricalBaselineWorkspace />}>
        <BaselineWorkspaceWithParams />
      </Suspense>
    </div>
  );
}
