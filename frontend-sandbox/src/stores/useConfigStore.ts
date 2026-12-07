import { create } from 'zustand';
import { persist } from 'zustand/middleware';

interface ConfigState {
  fiscalAlerts: boolean;
  wasteAlerts: boolean;
  autoSyncTPV: boolean;
  setFiscalAlerts: (enabled: boolean) => void;
  setWasteAlerts: (enabled: boolean) => void;
  setAutoSyncTPV: (enabled: boolean) => void;
}

export const useConfigStore = create<ConfigState>()(
  persist(
    (set) => ({
      fiscalAlerts: true,
      wasteAlerts: false,
      autoSyncTPV: true, // Default to Hybrid/Auto
      setFiscalAlerts: (enabled) => set({ fiscalAlerts: enabled }),
      setWasteAlerts: (enabled) => set({ wasteAlerts: enabled }),
      setAutoSyncTPV: (enabled) => set({ autoSyncTPV: enabled }),
    }),
    {
      name: 'simbionte-config-storage',
    }
  )
);
