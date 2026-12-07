import React from "react";
import { Skeleton } from "@/components/ui";

export default function CostsLoading() {
  return (
    <div className="container mx-auto p-4 md:p-6 space-y-8 max-w-6xl animate-in fade-in duration-300">
      {/* Header */}
      <div className="flex items-center gap-4">
        <Skeleton variant="circular" className="w-10 h-10" />
        <div className="space-y-1.5">
          <Skeleton className="w-48 md:w-60 h-8 rounded-lg" />
          <Skeleton className="w-64 md:w-96 h-4 rounded opacity-60" />
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {/* Left Column: KPI Gauge Skeleton */}
        <div className="md:col-span-1 space-y-6">
          <div className="p-6 rounded-2xl bg-zinc-950/50 border border-white/5 space-y-6 flex flex-col items-center min-h-[300px]">
            <div className="w-full space-y-1.5">
              <Skeleton className="w-32 h-5 rounded" />
              <Skeleton className="w-48 h-3 rounded opacity-60" />
            </div>
            <Skeleton variant="circular" className="w-40 h-40" />
            <Skeleton className="w-24 h-6 rounded" />
          </div>

          <div className="p-5 rounded-2xl bg-white/5 border border-white/5 space-y-3 min-h-[120px]">
            <div className="flex items-center gap-2.5">
              <Skeleton className="w-8 h-8 rounded-lg" />
              <Skeleton className="w-24 h-4 rounded" />
            </div>
            <Skeleton className="w-full h-3 rounded opacity-60" />
            <Skeleton className="w-4/5 h-3 rounded opacity-60" />
          </div>
        </div>

        {/* Right Column: Menu Matrix Skeleton */}
        <div className="md:col-span-2">
          <div className="p-6 rounded-2xl bg-zinc-950/50 border border-white/5 space-y-6 min-h-[440px]">
            <div className="flex justify-between items-center">
              <div className="space-y-1.5">
                <Skeleton className="w-40 h-6 rounded" />
                <Skeleton className="w-64 h-3.5 rounded opacity-60" />
              </div>
              <Skeleton className="w-28 h-8 rounded-lg" />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {Array.from({ length: 4 }).map((_, idx) => (
                <div key={idx} className="p-4 rounded-xl border border-white/5 bg-white/[0.02] space-y-3">
                  <div className="flex justify-between">
                    <Skeleton className="w-28 h-4 rounded" />
                    <Skeleton className="w-16 h-4 rounded-full" />
                  </div>
                  <Skeleton className="w-20 h-5 rounded" />
                  <Skeleton className="w-full h-2 rounded-full" />
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
