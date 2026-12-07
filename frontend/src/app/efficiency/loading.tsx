import React from "react";
import { Skeleton, ChartContainerSkeleton } from "@/components/ui";

export default function EfficiencyLoading() {
  return (
    <div className="container mx-auto p-4 md:p-6 space-y-5 md:space-y-8 max-w-6xl animate-in fade-in duration-300">
      {/* Header */}
      <div className="flex items-start md:items-center gap-3 md:gap-4">
        <Skeleton variant="circular" className="w-10 h-10" />
        <div className="space-y-1.5">
          <Skeleton className="w-48 md:w-64 h-8 rounded-lg" />
          <Skeleton className="w-64 md:w-80 h-4 rounded opacity-60" />
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 md:gap-6">
        {/* Left Column: Stats */}
        <div className="md:col-span-1 space-y-4">
          <div className="p-4 md:p-6 rounded-xl bg-blue-500/10 border border-blue-500/20 space-y-3 min-h-[120px]">
            <div className="flex items-center gap-2">
              <Skeleton className="w-5 h-5 rounded" />
              <Skeleton className="w-24 h-4 rounded" />
            </div>
            <Skeleton className="w-16 h-8 rounded" />
            <Skeleton className="w-32 h-3 rounded opacity-60" />
          </div>

          <div className="p-4 md:p-6 rounded-xl bg-purple-500/10 border border-purple-500/20 space-y-3 min-h-[120px]">
            <div className="flex items-center gap-2">
              <Skeleton className="w-5 h-5 rounded" />
              <Skeleton className="w-24 h-4 rounded" />
            </div>
            <Skeleton className="w-20 h-8 rounded" />
            <Skeleton className="w-40 h-3 rounded opacity-60" />
          </div>
        </div>

        {/* Right Column: Main Chart */}
        <div className="md:col-span-2">
          <ChartContainerSkeleton height="h-[200px] md:h-[300px]" />
        </div>
      </div>

      {/* Ingestion Box Skeleton */}
      <div className="p-8 rounded-2xl border-2 border-dashed border-white/5 bg-white/[0.02] flex flex-col items-center justify-center space-y-4 min-h-[180px]">
        <Skeleton variant="circular" className="w-12 h-12" />
        <Skeleton className="w-48 h-5 rounded" />
        <Skeleton className="w-64 h-3 rounded opacity-60" />
      </div>
    </div>
  );
}
