/**
 * stores/posStore.ts
 * ------------------
 * Zustand store global para la gestión de conexiones POS / TPV.
 *
 * Responsabilidades:
 *   - Cachea la lista de conexiones activas del usuario para evitar fetches redundantes.
 *   - Gestiona el estado de polling cuando sync_status === 'SYNCING'.
 *   - Expone acciones para conectar, desconectar y sincronizar conexiones.
 *
 * Prevención de Memory Leaks (crítico):
 *   - El polling se controla desde el componente (POSManager.tsx) mediante
 *     useEffect + clearInterval al desmontar.
 *   - El store solo almacena datos; nunca gestiona timers directamente.
 */

import { create } from 'zustand';

// ---------------------------------------------------------------------------
// Tipos
// ---------------------------------------------------------------------------

export type POSProvider = 'AGORA' | 'REDSYS' | 'SQUARE' | 'LIGHTSPEED' | 'GENERIC' | 'POSTER';

export type POSSyncStatus = 'PENDING' | 'SYNCING' | 'COMPLETED' | 'FAILED';

export interface POSConnection {
  id: number;
  provider_name: POSProvider;
  provider_display: string;
  merchant_id: string;
  api_url?: string | null;
  is_active: boolean;
  sync_status: POSSyncStatus;
  sync_status_display: string;
  last_sync: string | null;
  created_at: string;
  updated_at: string;
}

export interface POSConnectPayload {
  provider_name: POSProvider;
  api_key?: string;
  access_token?: string;
  refresh_token?: string;
  merchant_id?: string;
  api_url?: string;
}

// ---------------------------------------------------------------------------
// Estado e interfaz del store
// ---------------------------------------------------------------------------

interface POSState {
  /** Lista de conexiones activas del usuario (cacheada). */
  connections: POSConnection[];
  /** True mientras se está cargando la lista inicial. */
  isLoading: boolean;
  /** ID de la conexión en proceso de conexión (UI loading). */
  connectingProvider: POSProvider | null;
  /** Error global del módulo POS. */
  error: string | null;

  // --- Acciones ---
  setConnections: (connections: POSConnection[]) => void;
  updateConnection: (id: number, partial: Partial<POSConnection>) => void;
  addConnection: (connection: POSConnection) => void;
  removeConnection: (id: number) => void;
  setLoading: (loading: boolean) => void;
  setConnectingProvider: (provider: POSProvider | null) => void;
  setError: (error: string | null) => void;
  clearError: () => void;
  reset: () => void;

  /** Devuelve las conexiones que están en estado SYNCING (para polling). */
  getSyncingConnections: () => POSConnection[];
  /** Devuelve si un proveedor ya tiene conexión activa. */
  isProviderConnected: (provider: POSProvider) => boolean;
}

// ---------------------------------------------------------------------------
// Store
// ---------------------------------------------------------------------------

export const usePOSStore = create<POSState>((set, get) => ({
  connections: [],
  isLoading: false,
  connectingProvider: null,
  error: null,

  setConnections: (connections) => set({ connections }),

  updateConnection: (id, partial) =>
    set((state) => ({
      connections: state.connections.map((c) =>
        c.id === id ? { ...c, ...partial } : c
      ),
    })),

  addConnection: (connection) =>
    set((state) => ({
      connections: [connection, ...state.connections.filter((c) => c.id !== connection.id)],
    })),

  removeConnection: (id) =>
    set((state) => ({
      connections: state.connections.filter((c) => c.id !== id),
    })),

  setLoading: (loading) => set({ isLoading: loading }),

  setConnectingProvider: (provider) => set({ connectingProvider: provider }),

  setError: (error) => set({ error }),

  clearError: () => set({ error: null }),

  reset: () =>
    set({
      connections: [],
      isLoading: false,
      connectingProvider: null,
      error: null,
    }),

  getSyncingConnections: () =>
    get().connections.filter((c) => c.sync_status === 'SYNCING' || c.sync_status === 'PENDING'),

  isProviderConnected: (provider) =>
    get().connections.some((c) => c.provider_name === provider && c.is_active),
}));
