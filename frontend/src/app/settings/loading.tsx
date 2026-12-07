import React from "react";
import { Skeleton, StreakCalendarSkeleton, BadgesGallerySkeleton } from "@/components/ui";

export default function SettingsLoading() {
  return (
    <div className="container mx-auto p-4 md:p-6 space-y-8 max-w-4xl animate-in fade-in duration-300">
      {/* Header */}
      <div className="flex items-center gap-4">
        <Skeleton variant="circular" className="w-10 h-10" />
        <div className="space-y-1.5">
          <Skeleton className="w-44 md:w-56 h-8 rounded-lg" />
          <Skeleton className="w-64 md:w-80 h-4 rounded opacity-60" />
        </div>
      </div>

      {/* Pricing/PRO Banner Skeleton */}
      <div className="p-6 rounded-2xl border border-primary/20 bg-primary/5 space-y-6 min-h-[220px]">
        <div className="flex justify-between items-start">
          <div className="space-y-2">
            <Skeleton className="w-48 h-6 rounded" />
            <Skeleton className="w-72 max-w-full h-3 rounded opacity-60" />
          </div>
          <Skeleton className="w-24 h-10 rounded-lg" />
        </div>
        <Skeleton className="w-full h-12 rounded-xl" />
      </div>

      {/* Gamification Skeletons */}
      <div className="space-y-6">
        <div className="p-6 rounded-2xl border border-white/5 bg-zinc-950/50">
          <StreakCalendarSkeleton />
        </div>
        <div className="p-6 rounded-2xl border border-white/5 bg-zinc-950/50">
          <BadgesGallerySkeleton count={4} />
        </div>
      </div>

      {/* Directory Links Skeleton */}
      <div className="rounded-2xl border border-white/5 bg-zinc-900/40 p-6 space-y-4">
        <Skeleton className="w-48 h-5 rounded" />
        <div className="space-y-3">
          <Skeleton className="w-full h-16 rounded-xl" />
          <Skeleton className="w-full h-16 rounded-xl" />
        </div>
      </div>
    </div>
  );
}
