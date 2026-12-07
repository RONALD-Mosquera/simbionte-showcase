import React from "react";
import { Skeleton, POSGridSkeleton } from "@/components/ui";

export default function ConnectTpvLoading() {
  return (
    <div className="min-h-screen bg-background p-4 md:p-8 flex flex-col animate-in fade-in duration-300">
      <header className="mb-6 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Skeleton variant="circular" className="w-10 h-10" />
          <div className="space-y-1.5">
            <Skeleton className="w-48 md:w-64 h-7 rounded-lg" />
            <Skeleton className="w-64 md:w-96 h-4 rounded opacity-60" />
          </div>
        </div>
        <Skeleton className="w-32 h-10 rounded-xl" />
      </header>

      <main className="flex-1 max-w-6xl mx-auto w-full">
        <POSGridSkeleton count={4} />
      </main>
    </div>
  );
}
