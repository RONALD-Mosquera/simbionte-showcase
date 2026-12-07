import { DashboardMetrics, FinanceMetrics, LedgerOperation } from '@/services/api';

export const MOCK_OPERATIONS: LedgerOperation[] = [
  { 
    id: '1', type: 'invoice', title: 'Proveedor Mercadona', description: 'Compra semanal de insumos frescos', amount: -450.20, date: new Date(Date.now() - 1000 * 60 * 60 * 2).toISOString(), status: 'COMPLETED', paymentStatus: 'PAID',
    extractedItems: [
        { name: '10kg Tomates de Pera', quantity: 1, price: 45.00 },
        { name: 'Caja Lechuga Iceberg', quantity: 5, price: 15.20 }
    ],
    aiWarnings: ["⚠️ El proveedor subió el precio del 'Tomate' un 15% respecto a la semana pasada."]
  },
  { 
    id: '2', type: 'z_report', title: 'Cierre Z Terminal 1', description: 'Turno mañana (TPV y Efectivo)', amount: 1250.00, date: new Date(Date.now() - 1000 * 60 * 60 * 12).toISOString(), status: 'COMPLETED', paymentStatus: 'N/A',
    aiWarnings: ["⚠️ Diferencia de 5.20€ entre lo reportado por TPV y efectivo contado."]
  },
  { id: '3', type: 'balance', title: 'Ingreso Manual (Bóveda)', description: 'Ajuste de caja fuerte por gerente', amount: 5000.00, date: new Date(Date.now() - 1000 * 60 * 60 * 24).toISOString(), status: 'COMPLETED', paymentStatus: 'N/A' },
  { 
    id: '6', type: 'invoice', title: 'Factura Eléctrica (Iberdrola)', description: 'Recibo mensual de luz comercial', amount: -210.00, date: new Date(Date.now() - 1000 * 60 * 60 * 48).toISOString(), status: 'COMPLETED', paymentStatus: 'PENDING_PAYMENT', dueDate: new Date(Date.now() + 1000 * 60 * 60 * 120).toISOString(),
    extractedItems: [{ name: 'Consumo Energía KWh', quantity: 1, price: 210.00 }]
  },
  { id: '5', type: 'bank_sync', title: 'BBVA Webhook', description: 'Fallo de autenticación token', amount: undefined, date: new Date(Date.now() - 1000 * 60 * 60 * 72).toISOString(), status: 'ERROR', paymentStatus: 'N/A' },
  { 
    id: '8', type: 'invoice', title: 'Distribuidora Carnes Selectas', description: 'Pedido mensual congelado', amount: -1540.00, date: new Date(Date.now() - 1000 * 60 * 60 * 200).toISOString(), status: 'COMPLETED', paymentStatus: 'OVERDUE', dueDate: new Date(Date.now() - 1000 * 60 * 60 * 48).toISOString(),
    extractedItems: [{ name: 'Corte Premium Entrecot', quantity: 10, price: 154.00 }, { name: 'Pollo Pechuga', quantity: 20, price: 80.00 }],
    aiWarnings: ["⚠️ Detectado cargo duplicado de 'Distribuidora Carnes Selectas' en el último mes."]
  },
];

export const mockDashboardMetrics_HERMES_DEFCON: DashboardMetrics = {
    gross_margin: 24.5, // Terrible
    gross_margin_trend: -12.4,
    food_cost: 45.2, // Way above target
    food_cost_target: 28.0,
    food_cost_trend: 15.5,
    weekly_savings: -850, // Negative savings
    alerts: [
        {
            id: 901,
            severity: 'critical',
            type: 'HERMES_DEFCON',
            title: 'RIESGO DE QUIEBRA',
            description: 'El Food Cost ha superado el 45%. Margen bruto crítico. Acción requerida inmediata.',
            created_at: new Date().toISOString()
        },
        {
            id: 902,
            severity: 'high',
            type: 'FRAUD_ALERT',
            title: 'Descuadre de Caja (Z)',
            description: 'Diferencia de 125.50€ en TPV 1 respecto a Ledger bancario.',
            created_at: new Date().toISOString()
        }
    ]
};

export const mockFinanceMetrics_HERMES_DEFCON: FinanceMetrics = {
    active_integrations: [{ id: 1, name: 'Banco Santander', status: 'ERROR' }],
    current_balance: 1250.45,
    cashflow_history: [
        { date: '01/05', balance: 5000 },
        { date: '10/05', balance: 4200 },
        { date: '20/05', balance: 1800 },
        { date: '30/05', balance: 1250 }
    ],
    fiscal_health_score: 35, // Very bad
    risky_movements: [
        { id: 'tx_1', description: 'Gasto inesperado', amount: 800 }
    ]
};

export const scenarios = {
    'hermes_defcon': {
        dashboard: mockDashboardMetrics_HERMES_DEFCON,
        finance: mockFinanceMetrics_HERMES_DEFCON
    },
    'default': {
        dashboard: {
            gross_margin: 68.5,
            gross_margin_trend: 2.4,
            food_cost: 28.2,
            food_cost_target: 28.0,
            food_cost_trend: -1.5,
            weekly_savings: 1880,
            alerts: []
        },
        finance: {
            active_integrations: [],
            current_balance: 8500,
            cashflow_history: [],
            fiscal_health_score: 100,
            risky_movements: []
        }
    }
};
