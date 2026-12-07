import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';
import { User } from '@/features/auth/types';
import { useChatStore } from '@/store/chatStore';
import { useBaselineStore } from '@/stores/baselineStore';
import { useEfficiencyStore } from '@/stores/efficiencyStore';
import { usePOSStore } from '@/stores/posStore';

interface AuthState {
  _hasHydrated: boolean;
  isAuthenticated: boolean;
  user: User | null;
  accessToken: string | null;
  refreshToken: string | null;
  setHasHydrated: (state: boolean) => void;
  setAuth: (access: string, refresh: string, user?: User) => void;
  updateTokens: (access: string, refresh?: string) => void;
  setUser: (user: User) => void;
  updateUserPhone: (phone: string) => void;
  isBankConnected: boolean;
  setBankConnected: (status: boolean) => void;
  logout: () => void;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      _hasHydrated: false,
      isAuthenticated: false,
      user: null,
      accessToken: null,
      refreshToken: null,
      isBankConnected: false,

      setHasHydrated: (state) => set({ _hasHydrated: state }),
      setBankConnected: (status) => set({ isBankConnected: status }),

      setAuth: (access, refresh, user) =>
        set((state) => ({
          accessToken: access,
          refreshToken: refresh,
          isAuthenticated: true,
          user: user || state.user,
        })),

      updateTokens: (access, refresh) =>
        set((state) => ({
          accessToken: access,
          refreshToken: refresh ?? state.refreshToken,
          isAuthenticated: true,
        })),

      setUser: (user) => set({ user }),

      updateUserPhone: (phone) =>
        set((state) => ({
          user: state.user ? { ...state.user, phone } : null,
        })),

      logout: () => {
        if (typeof window !== 'undefined') {
          try {
            sessionStorage.removeItem('google_oauth_state');
            sessionStorage.removeItem('post_auth_redirect');
            sessionStorage.removeItem('simbionte_mock_advisor_links_v1');
            localStorage.removeItem('user_avatar');
            localStorage.removeItem('mockRestaurantData');
            localStorage.removeItem('mockBaselineState');
          } catch {
            // Ignorar errores de acceso a storage
          }
        }
        try {
          const chatStore = useChatStore.getState();
          chatStore.clearHistory();
          chatStore.setHasUnreadCriticalAlert(false);
          chatStore.closeChat();
        } catch {
          // Ignorar si chatStore aún no está inicializado
        }
        try {
          useBaselineStore.getState().reset();
          useEfficiencyStore.getState().reset();
          usePOSStore.getState().reset();
        } catch {
          // Ignorar si los stores aún no están inicializados
        }
        set({
          isAuthenticated: false,
          user: null,
          accessToken: null,
          refreshToken: null,
          isBankConnected: false,
        });
      },
    }),
    {
      name: 'auth-storage',
      storage: createJSONStorage(() => sessionStorage),
      onRehydrateStorage: () => (state) => {
        if (state) {
          state.setHasHydrated(true);
        }
      },
    }
  )
);
