import React from "react";
import { Skeleton, LedgerHistorySkeleton } from "@/components/ui";

export default function HistoryLoading() {
  return (
    <div className="container mx-auto p-4 md:p-6 pb-24 space-y-8 max-w-5xl animate-in fade-in duration-300">
      {/* Header Skeleton */}
      <div className="flex flex-col gap-2">
        <Skeleton className="w-32 h-4 rounded mb-2" />
        <div className="space-y-1.5">
          <Skeleton className="w-56 md:w-72 h-8 rounded-lg" />
          <Skeleton className="w-64 md:w-96 h-4 rounded opacity-60" />
        </div>
      </div>

      {/* Control Panel (Search & Fast Pills) */}
      <div className="space-y-4 bg-white/5 border border-white/5 rounded-xl p-4">
        <Skeleton className="w-full h-10 rounded-lg" />
        <div className="flex flex-wrap gap-2 pt-2">
          <Skeleton className="w-20 h-8 rounded-full" />
          <Skeleton className="w-24 h-8 rounded-full" />
          <Skeleton className="w-24 h-8 rounded-full" />
          <Skeleton className="w-24 h-8 rounded-full" />
          <Skeleton className="w-32 h-8 rounded-full" />
          <Skeleton className="w-28 h-8 rounded-full" />
        </div>
      </div>

      {/* Rows Skeleton */}
      <LedgerHistorySkeleton count={6} />
    </div>
  );
}
