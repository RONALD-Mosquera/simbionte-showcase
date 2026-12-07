import React from "react";
import { Skeleton, AlertsListSkeleton } from "@/components/ui";

export default function AlertsLoading() {
  return (
    <div className="container mx-auto p-4 md:p-6 space-y-8 max-w-5xl animate-in fade-in duration-300">
      {/* Header Skeleton */}
      <div className="flex items-center gap-4">
        <Skeleton variant="circular" className="w-10 h-10" />
        <div className="space-y-1.5">
          <Skeleton className="w-48 md:w-60 h-8 rounded-lg" />
          <Skeleton className="w-64 md:w-96 h-4 rounded opacity-60" />
        </div>
      </div>

      {/* Filter and Count Skeleton */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <Skeleton className="w-40 h-6 rounded" />
        <div className="flex gap-2">
          <Skeleton className="w-16 h-8 rounded-lg" />
          <Skeleton className="w-16 h-8 rounded-lg" />
          <Skeleton className="w-16 h-8 rounded-lg" />
          <Skeleton className="w-16 h-8 rounded-lg" />
        </div>
      </div>

      {/* Alerts List Skeleton */}
      <AlertsListSkeleton count={4} />
    </div>
  );
}
