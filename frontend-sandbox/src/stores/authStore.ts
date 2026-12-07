import { create } from 'zustand';
import { persist } from 'zustand/middleware';

// Type definition moved here from features/auth (auth module deleted — sandbox-only)
export interface User {
  id?: number;
  email?: string;
  first_name?: string;
  last_name?: string;
  restaurant_id?: number | null;
  role?: string;
  is_pro?: boolean;
}

interface AuthState {
  isAuthenticated: boolean;
  user: User | null;
  accessToken: string | null;
  refreshToken: string | null;
  isHydrated: boolean;
  isLeadCaptured: boolean;
  setAuth: (access: string, refresh: string, user?: User) => void;
  setUser: (user: User) => void;
  logout: () => void;
  setHydrated: (state: boolean) => void;
  setLeadCaptured: (status: boolean) => void;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      isAuthenticated: false,
      user: null,
      accessToken: null,
      refreshToken: null,
      isHydrated: false,
      isLeadCaptured: false,

      setAuth: (access, refresh, user) => 
        set((state) => ({ 
          accessToken: access, 
          refreshToken: refresh, 
          isAuthenticated: true,
          user: user || state.user 
        })),

      setUser: (user) => set({ user }),

      logout: () => set({ isAuthenticated: false, user: null, accessToken: null, refreshToken: null }),
      
      setHydrated: (state) => set({ isHydrated: state }),

      setLeadCaptured: (status) => set({ isLeadCaptured: status })
    }),
    {
      name: 'auth-storage',
      onRehydrateStorage: () => (state) => {
        state?.setHydrated(true);
      }
    }
  )
);
