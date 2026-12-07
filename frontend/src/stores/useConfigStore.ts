import { create } from 'zustand';
import { persist } from 'zustand/middleware';

interface ConfigState {
  cfoAlerts: boolean;
  fiscalAlerts: boolean;
  wasteAlerts: boolean;
  autoSyncTPV: boolean;
  setCfoAlerts: (enabled: boolean) => void;
  setFiscalAlerts: (enabled: boolean) => void;
  setWasteAlerts: (enabled: boolean) => void;
  setAutoSyncTPV: (enabled: boolean) => void;
}

export const useConfigStore = create<ConfigState>()(
  persist(
    (set) => ({
      cfoAlerts: true,
      fiscalAlerts: true,
      wasteAlerts: false,
      autoSyncTPV: true, // Default to Hybrid/Auto
      setCfoAlerts: (enabled) => set({ cfoAlerts: enabled }),
      setFiscalAlerts: (enabled) => set({ fiscalAlerts: enabled }),
      setWasteAlerts: (enabled) => set({ wasteAlerts: enabled }),
      setAutoSyncTPV: (enabled) => set({ autoSyncTPV: enabled }),
    }),
    {
      name: 'simbionte-config-storage',
    }
  )
);
