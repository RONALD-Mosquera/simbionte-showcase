"use client"

import React from "react"
import { StreakHeader } from "@/features/gamification/components/StreakHeader"
import { AvatarUploader } from "./AvatarUploader"
import { SimbionteLogo } from "@/components/SimbionteLogo"
import Link from 'next/link'
import { LogOut, Settings, Bell } from "lucide-react"
import { useRouter, usePathname } from 'next/navigation'
import { SettingsModal } from "./SettingsModal"
import { TrialCalibrationBanner } from "./TrialCalibrationBanner"
import { TrialExportLockedModal } from "@/components/billing/TrialExportLockedModal"
import { useAuthStore } from "@/stores/authStore"
import { api } from "@/services/apiGateway"
import { isAdvisorPortalPath, isAuthOrCallbackPath, isBaselineOnboardingPath, needsOwnerOnboarding } from "@/lib/authRouting"

export function Header() {
  const router = useRouter();
  const pathname = usePathname();
  const { accessToken, user, logout } = useAuthStore();
  const [isSettingsOpen, setIsSettingsOpen] = React.useState(false);
  const [fetchedRestaurant, setFetchedRestaurant] = React.useState<{
    userId?: number;
    restaurantId?: number;
    name: string;
  } | null>(null);
  const [hasActiveAlerts, setHasActiveAlerts] = React.useState(false);

  const isAuthPath = isAuthOrCallbackPath(pathname) || isBaselineOnboardingPath(pathname) || isAdvisorPortalPath(pathname);
  const shouldSkipRestaurantFetch =
    isAuthPath || !accessToken || needsOwnerOnboarding(user);

  React.useEffect(() => {
    if (shouldSkipRestaurantFetch) {
      return;
    }

    let ignore = false;
    const currentUserId = user?.id;
    const expectedRestaurantId = user?.restaurant_id ?? user?.restaurant?.id;

    const fetchHeaderData = async () => {
      const [restResult, alertsResult] = await Promise.allSettled([
        api.getRestaurant(),
        api.getAlerts(),
      ]);
      if (ignore) return;

      if (restResult.status === 'fulfilled') {
        const rest = restResult.value;
        if (rest && rest.name && (!expectedRestaurantId || rest.id === expectedRestaurantId)) {
          setFetchedRestaurant({
            userId: currentUserId,
            restaurantId: rest.id,
            name: rest.name,
          });
        } else if (user?.restaurant?.name) {
          setFetchedRestaurant({
            userId: currentUserId,
            restaurantId: user.restaurant.id,
            name: user.restaurant.name,
          });
        }
      } else if (user?.restaurant?.name) {
        setFetchedRestaurant({
          userId: currentUserId,
          restaurantId: user.restaurant.id,
          name: user.restaurant.name,
        });
      }

      if (alertsResult.status === 'fulfilled') {
        setHasActiveAlerts(Array.isArray(alertsResult.value) && alertsResult.value.length > 0);
      } else {
        setHasActiveAlerts(false);
      }
    };

    void fetchHeaderData();

    // Listen for updates from SettingsModal, onboarding, balance or alerts changes
    const handleUpdate = () => {
      void fetchHeaderData();
    };
    window.addEventListener('profileUpdated', handleUpdate);
    window.addEventListener('balanceUpdated', handleUpdate);
    window.addEventListener('alertsUpdated', handleUpdate);
    return () => {
      ignore = true;
      window.removeEventListener('profileUpdated', handleUpdate);
      window.removeEventListener('balanceUpdated', handleUpdate);
      window.removeEventListener('alertsUpdated', handleUpdate);
    };
  }, [shouldSkipRestaurantFetch, user?.id, user?.restaurant_id, user?.restaurant?.id, user?.restaurant?.name]);

  // Hide header on login, register, onboarding and OAuth callback pages
  if (isAuthPath) return null;

  const storeRestaurantName =
    user?.restaurant?.name &&
    (!user?.restaurant_id || user?.restaurant?.id === user.restaurant_id)
      ? user.restaurant.name
      : undefined;

  const validFetchedRestaurantName =
    !shouldSkipRestaurantFetch &&
    fetchedRestaurant &&
    fetchedRestaurant.userId === user?.id &&
    (!user?.restaurant_id || fetchedRestaurant.restaurantId === user.restaurant_id)
      ? fetchedRestaurant.name
      : undefined;

  const showAlertDot = !shouldSkipRestaurantFetch && hasActiveAlerts;

  const restaurantName =
    storeRestaurantName ||
    validFetchedRestaurantName ||
    "Mi Restaurante";

  const handleLogout = () => {
    logout();
    router.push('/login');
  };

  return (
    <>
      <header className="flex justify-between items-center px-2.5 py-3 sm:p-4 md:p-6 bg-gradient-to-b from-[#0a0a0a]/90 to-transparent backdrop-blur-sm sticky top-0 z-40 gap-1.5 sm:gap-3">
        <div className="flex items-center gap-2 md:gap-3 flex-shrink-0 min-w-0">
          <div className="h-8 w-8 md:h-10 md:w-10 rounded-xl bg-primary/10 border border-primary/20 flex items-center justify-center overflow-hidden flex-shrink-0">
               <SimbionteLogo showText={false} className="w-6 h-6 md:w-8 md:h-8" />
          </div>
          <div className="min-w-0">
             <p className="text-muted-foreground text-[10px] md:text-sm font-medium leading-tight">Buenas tardes,</p>
             <h1 className="text-sm md:text-xl font-bold tracking-tight text-white truncate max-w-[96px] sm:max-w-[160px] md:max-w-none">Chef {restaurantName}</h1>
          </div>
        </div>
        
        <div className="flex items-center gap-1 md:gap-2 flex-shrink-0">
          {/* Dynamic Streak Widget */}
          <StreakHeader />

          {/* Alerts / Notifications */}
          <Link 
            href="/alerts"
            className="relative p-1.5 md:p-2 rounded-xl bg-white/5 border border-white/5 text-muted-foreground hover:bg-white/10 hover:text-white transition-colors"
            title="Notificaciones"
          >
            <Bell className="h-4 w-4 md:h-5 md:w-5" />
            {showAlertDot && (
              <span className="absolute top-1 right-1.5 h-1.5 w-1.5 bg-red-500 rounded-full border border-[#0a0a0a]"></span>
            )}
          </Link>
          
          {/* Profile Area */}
          <div className="flex items-center gap-1">
            <AvatarUploader />
            
            <button 
              type="button"
              onClick={() => setIsSettingsOpen(true)}
              className="flex p-1.5 md:p-2 rounded-xl bg-white/5 border border-white/5 text-muted-foreground hover:bg-white/10 hover:text-white transition-colors"
              title="Configuración"
              aria-label="Abrir configuración de perfil"
            >
              <Settings className="h-4 w-4 md:h-5 md:w-5" />
            </button>
          </div>


          {/* Logout Button */}
          <button 
            onClick={handleLogout}
            className="flex p-1.5 md:p-2 rounded-xl bg-red-500/10 border border-red-500/20 text-red-500 hover:bg-red-500/20 transition-colors ml-1"
            title="Cerrar sesión"
          >
            <LogOut className="h-4 w-4 md:h-5 md:w-5" />
          </button>
        </div>

        <SettingsModal 
          isOpen={isSettingsOpen} 
          onClose={() => setIsSettingsOpen(false)} 
        />
      </header>
      <TrialCalibrationBanner />
      <TrialExportLockedModal />
    </>
  )
}
