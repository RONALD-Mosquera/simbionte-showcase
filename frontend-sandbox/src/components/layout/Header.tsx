"use client"

import React from "react"
import Link from 'next/link'
import { StreakHeader } from "@/features/gamification/components/StreakHeader"
import { LogOut } from "lucide-react"
import { SimbionteLogo } from "@/components/SimbionteLogo"
import { useAuthStore } from "@/stores/authStore"

export function Header() {
  const [userName, setUserName] = React.useState<string>("Usuario Demo");

  React.useEffect(() => {
    // In Sandbox mode, we use the Demo User hardcoded.
    const demoUserStr = localStorage.getItem('demo_user');
    if (demoUserStr) {
       try {
         const user = JSON.parse(demoUserStr);
         if (user && typeof user.name === 'string') {
           setUserName(user.name);
         }
       } catch {
         setUserName("Usuario Demo");
       }
    }
  }, []);

  const handleLogout = () => {
    useAuthStore.getState().logout();
    localStorage.removeItem('access_token');
    localStorage.removeItem('refresh_token');
    window.location.href = "/demo";
  };

  return (
    <header className="flex justify-between items-center p-6 bg-gradient-to-b from-[#0a0a0a]/90 to-transparent backdrop-blur-sm sticky top-0 z-40">
      <div className="flex items-center gap-3">
        <div className="h-10 w-10 rounded-xl bg-primary/10 border border-primary/20 flex items-center justify-center overflow-hidden">
             <SimbionteLogo showText={false} className="w-6 h-6 md:w-8 md:h-8" />
        </div>
        <div>
           <p className="text-muted-foreground text-sm font-medium">Buenas tardes,</p>
           <h1 className="text-xl font-bold tracking-tight text-white">Chef {userName}</h1>
        </div>
      </div>
      
      <div className="flex items-center gap-2">
        {/* Dynamic Streak Widget */}
        <StreakHeader />
        
        {/* Upgrade / Pricing Button */}
        <Link 
          href="/upgrade" 
          className="flex items-center justify-center px-4 py-2 rounded-full bg-gradient-to-r from-[#ccff00] to-emerald-500 text-zinc-950 font-bold text-xs uppercase hover:scale-105 transition-transform shadow-[0_0_15px_rgba(204,255,0,0.3)] z-50 cursor-pointer"
        >
          Pásate a Pro
        </Link>
        
        {/* Profile Area */}
        <div className="flex items-center gap-1">
          <div className="w-10 h-10 rounded-full border border-white/10 flex items-center justify-center overflow-hidden bg-white/5">
            <SimbionteLogo showText={false} className="w-6 h-6 opacity-80" />
          </div>
        </div>


        {/* Logout Button */}
        <button 
          onClick={handleLogout}
          className="p-2 rounded-xl bg-red-500/10 border border-red-500/20 text-red-500 hover:bg-red-500/20 transition-colors"
          title="Cerrar sesión"
        >
          <LogOut className="h-5 w-5" />
        </button>
      </div>
    </header>
  )
}
