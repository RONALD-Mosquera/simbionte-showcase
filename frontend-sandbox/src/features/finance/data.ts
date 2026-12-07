export interface CashFlowPoint {
  date: string;
  balance: number;
  projected: boolean;
}

export const CASHFLOW_DATA: CashFlowPoint[] = Array.from({ length: 30 }, (_, i) => {
  const date = new Date();
  date.setDate(date.getDate() + i - 10); // Start 10 days ago
  
  // Simulation: Up on weekends, down on payments
  const base = 5000;
  const variation = Math.sin(i * 0.5) * 2000;
  let balance = base + variation + (i * 100);

  // Dip simulating a big payment in 15 days
  if (i > 25) balance -= 4000;

  return {
    date: date.toLocaleDateString('es-ES', { day: '2-digit', month: 'short' }),
    balance: Math.round(balance),
    projected: i > 10
  };
});

export const FISCAL_HEALTH_SCORE = 85;
export const RISKY_CASH_MOVEMENTS = [
  { id: 1, description: 'Pago Proveedor (Sin Fra)', amount: -1200, date: 'Hoy', risk: 'high' },
  { id: 2, description: 'Retirada Cajero', amount: -450, date: 'Ayer', risk: 'medium' },
];
