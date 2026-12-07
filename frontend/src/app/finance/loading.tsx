import React from "react";
import { Skeleton, ChartContainerSkeleton } from "@/components/ui";

export default function FinanceLoading() {
  return (
    <div className="container mx-auto p-4 md:p-6 space-y-5 md:space-y-8 max-w-6xl animate-in fade-in duration-300">
      {/* Header Skeleton */}
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <Skeleton variant="circular" className="w-10 h-10" />
          <div className="space-y-2">
            <div className="flex items-center gap-4">
              <Skeleton className="w-48 md:w-64 h-8 rounded-lg" />
              <Skeleton className="w-24 h-8 rounded-full" />
            </div>
            <Skeleton className="w-64 md:w-80 h-4 rounded opacity-60" />
          </div>
        </div>
      </div>

      {/* Main Layout Grid */}
      <div className="space-y-8">
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          {/* Main Chart Column: Cashflow */}
          <div className="lg:col-span-2">
            <ChartContainerSkeleton height="h-[220px] md:h-[320px]" />
          </div>

          {/* Right Sidebar: Anti-HERMES & Fiscal */}
          <div className="lg:col-span-1 space-y-6">
            {/* AntiHermes Card Skeleton */}
            <div className="rounded-2xl border border-white/5 bg-zinc-950/50 p-5 md:p-6 space-y-6 min-h-[340px]">
              <div className="space-y-1.5">
                <Skeleton className="w-44 h-5 rounded" />
                <Skeleton className="w-56 h-3 rounded opacity-60" />
              </div>
              <div className="flex justify-center py-4">
                <Skeleton variant="circular" className="w-28 h-28 md:w-36 md:h-36" />
              </div>
              <div className="space-y-2 pt-2">
                <Skeleton className="w-28 h-3 rounded" />
                <Skeleton className="w-full h-12 rounded-lg" />
              </div>
            </div>

            {/* Fiscal Projection Card Skeleton */}
            <div className="rounded-2xl border border-white/5 bg-zinc-950/50 p-5 md:p-6 space-y-4 min-h-[260px]">
              <div className="flex justify-between items-center">
                <Skeleton className="w-36 h-5 rounded" />
                <Skeleton className="w-28 h-7 rounded-lg" />
              </div>
              <div className="space-y-1">
                <Skeleton className="w-28 h-3 rounded opacity-60" />
                <Skeleton className="w-36 h-8 rounded" />
              </div>
              <Skeleton className="w-full h-16 rounded-xl" />
            </div>
          </div>
        </div>

        {/* Active Integrations Skeleton */}
        <div className="rounded-2xl border border-white/5 bg-zinc-950/40 p-6 space-y-4">
          <Skeleton className="w-40 h-5 rounded" />
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <Skeleton className="h-16 rounded-xl" />
            <Skeleton className="h-16 rounded-xl" />
            <Skeleton className="h-16 rounded-xl" />
          </div>
        </div>
      </div>
    </div>
  );
}
