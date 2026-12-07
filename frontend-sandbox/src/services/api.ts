// ── SANDBOX SERVICE — 100% MOCK DATA (no real network calls) ───────────────
// All methods resolve local promises. No backend connection required.

export interface DashboardAlert {
  id: number;
  severity: string;
  type: string;
  title: string;
  description: string;
  created_at: string;
}

export interface DashboardMetrics {
  gross_margin: number;
  gross_margin_trend: number;
  food_cost: number;
  food_cost_target: number;
  food_cost_trend: number;
  weekly_savings: number;
  alerts: DashboardAlert[];
}

export const api = {
  getDashboardMetrics: async (): Promise<DashboardMetrics> => {
    return new Promise((resolve) =>
      setTimeout(
        () =>
          resolve({
            gross_margin: 68,
            gross_margin_trend: 2.5,
            food_cost: 28.5,
            food_cost_target: 25,
            food_cost_trend: -1.2,
            weekly_savings: 450,
            alerts: [
              {
                id: 1,
                severity: 'CRITICAL',
                type: 'FRAUD_DETECTED',
                title: 'Riesgo fiscal Anti-HERMES de 120€',
                description: 'Se ha detectado una anomalía',
                created_at: new Date().toISOString(),
              },
              {
                id: 2,
                severity: 'MEDIUM',
                type: 'MERMA_RISK',
                title: 'Merma de tomates',
                description: 'Exceso de inventario perecedero',
                created_at: new Date().toISOString(),
              },
              {
                id: 3,
                severity: 'LOW',
                type: 'SAVINGS_OPPORTUNITY',
                title: 'Ahorro de luz',
                description: 'El consumo energético se redujo',
                created_at: new Date().toISOString(),
              },
            ],
          }),
        500
      )
    );
  },

  confirmPayment: async (_sessionId: string) => {
    return new Promise((resolve) => setTimeout(() => resolve({ success: true }), 300));
  },
};
