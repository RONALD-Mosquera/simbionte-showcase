'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { AlertCard } from './AlertCard';
import { Alert, AlertPriority, AlertType } from '../types';
import { Button } from '@/components/ui/button';
import { AlertsListSkeleton } from '@/components/ui';
import { api } from '@/services/apiGateway';

import { useConfigStore } from '@/stores/useConfigStore';
import { useAuthStore } from '@/stores/authStore';
import { useChatStore } from '@/store/chatStore';
import { resolveFeatureFlags } from '@/lib/featureFlags';
import { toast } from 'sonner';

interface RawAlert {
  id: number | string;
  type: string;
  title?: string;
  description: string;
  severity: string;
  amount?: number | null;
  created_at: string;
}

interface AlertTypeMeta {
  title: string;
  type: AlertType;
  category: Alert['category'];
  action: string;
  route?: string;
  chatDomain?: string;
}

const ALERT_TYPE_META: Record<string, AlertTypeMeta> = {
  FRAUD_DETECTED: {
    title: 'Fraude / Anomalía Fiscal',
    type: 'risk',
    category: 'fiscal',
    action: 'Auditar con CFO',
    chatDomain: 'fiscal',
  },
  MERMA_RISK: {
    title: 'Riesgo de Merma',
    type: 'warning',
    category: 'inventario',
    action: 'Ver Inventario',
    route: '/costs',
  },
  PRICE_SPIKE: {
    title: 'Subida de Precio',
    type: 'warning',
    category: 'costes',
    action: 'Ver Costes',
    route: '/costs',
  },
  PRIME_COST_HIGH: {
    title: 'Prime Cost Elevado',
    type: 'risk',
    category: 'costes',
    action: 'Analizar con CFO',
    chatDomain: 'costs',
  },
  OPPORTUNITY: {
    title: 'Oportunidad de Ahorro',
    type: 'opportunity',
    category: 'costes',
    action: 'Ver con CFO IA',
    chatDomain: 'general',
  },
  BREAK_EVEN_DEFICIT: {
    title: 'Déficit Punto de Equilibrio',
    type: 'risk',
    category: 'fiscal',
    action: 'Ver Finanzas',
    route: '/finance',
  },
  AEAT_TAX_RESERVE: {
    title: 'Reserva Hucha AEAT',
    type: 'warning',
    category: 'fiscal',
    action: 'Ver Fiscalidad',
    route: '/finance',
  },
  LABOR_COST_HIGH: {
    title: 'Coste de Personal Elevado',
    type: 'risk',
    category: 'personal',
    action: 'Ver Eficiencia',
    route: '/efficiency',
  },
  LABOR_COST_LOW: {
    title: 'Coste de Personal Bajo',
    type: 'warning',
    category: 'personal',
    action: 'Ver Eficiencia',
    route: '/efficiency',
  },
  BANK_SYNC_ERROR: {
    title: 'Error Sincronización Bancaria',
    type: 'risk',
    category: 'fiscal',
    action: 'Revisar Banco',
    route: '/connect-bank',
  },
  INVOICE_LIMIT: {
    title: 'Límite de Facturas Fair Use',
    type: 'warning',
    category: 'fiscal',
    action: 'Ver Planes',
    route: '/pricing',
  },
  STOCK_ALERT: {
    title: 'Alerta de Stock Mínimo',
    type: 'warning',
    category: 'inventario',
    action: 'Ver Inventario',
    route: '/costs',
  },
};

const DEFAULT_ALERT_META: AlertTypeMeta = {
  title: 'Notificación',
  type: 'warning',
  category: 'costes',
  action: 'Analizar con CFO',
  chatDomain: 'general',
};

function mapSeverity(severity: string): AlertPriority {
  switch (severity) {
    case 'CRITICAL':
    case 'HIGH':
      return 'high';
    case 'MEDIUM':
      return 'medium';
    case 'LOW':
    default:
      return 'low';
  }
}

export function AlertsList() {
  const router = useRouter();
  const user = useAuthStore((state) => state.user);
  const flags = resolveFeatureFlags(user);
  const openWithPrompt = useChatStore((state) => state.openWithPrompt);
  const [alerts, setAlerts] = useState<RawAlert[]>([]);
  const [loading, setLoading] = useState(true);
  const [filterPriority, setFilterPriority] = useState<AlertPriority | 'all'>('all');
  const filterType: AlertType | 'all' = 'all';
  const { fiscalAlerts, wasteAlerts } = useConfigStore();

  useEffect(() => {
    void fetchAlerts();
  }, []);

  const fetchAlerts = async () => {
    try {
      setLoading(true);
      const data = await api.getAlerts();
      setAlerts(data);
    } catch {
      toast.error("Error al sincronizar alertas", {
        description: "No se pudieron obtener las recomendaciones de la IA.",
      });
    } finally {
      setLoading(false);
    }
  };

  const processedAlerts = alerts.map((a) => {
    const meta = ALERT_TYPE_META[a.type] ?? DEFAULT_ALERT_META;
    const numericAmount =
      typeof a.amount === 'number' && Number.isFinite(a.amount) ? a.amount : 0;
    let actionLabel = meta.action;
    if (meta.route === '/connect-bank' && !flags.openBanking) {
      actionLabel = 'Ir a Finanzas';
    } else if (meta.route === '/pricing' && !flags.billingCheckout) {
      actionLabel = 'Ver Ajustes';
    } else if (!meta.route && meta.chatDomain && !flags.cfoChat) {
      actionLabel = meta.category === 'fiscal' ? 'Ver Finanzas' : 'Ver Costes';
    }
    return {
      id: String(a.id),
      rawType: a.type,
      title: a.title || meta.title,
      description: a.description,
      priority: mapSeverity(a.severity),
      type: meta.type,
      category: meta.category,
      amount: numericAmount,
      currency: '€',
      actionLabel,
      date: new Date(a.created_at).toLocaleDateString('es-ES'),
    };
  });

  const handleAction = async (id: string, action: 'accept' | 'dismiss') => {
    if (action === 'dismiss') {
      try {
        await api.dismissAlert(Number(id));
        setAlerts((prev) => prev.filter((a) => String(a.id) !== id));
      } catch {
        toast.error("No se pudo descartar la alerta. Inténtalo de nuevo.");
      }
      return;
    }

    const target = processedAlerts.find((a) => a.id === id);
    if (!target) return;

    const meta = ALERT_TYPE_META[target.rawType] ?? DEFAULT_ALERT_META;
    if (meta.route === '/connect-bank' && !flags.openBanking) {
      router.push('/finance');
      return;
    }
    if (meta.route === '/pricing' && !flags.billingCheckout) {
      router.push('/config');
      return;
    }
    if (meta.route) {
      router.push(meta.route);
      return;
    }

    if (target.category === 'personal') {
      router.push('/efficiency');
      return;
    }
    if (target.category === 'inventario') {
      router.push('/costs');
      return;
    }
    if (!flags.cfoChat) {
      router.push(target.category === 'fiscal' ? '/finance' : '/costs');
      return;
    }

    openWithPrompt(
      `Analiza esta alerta (${target.title}): ${target.description}`,
      { domain: meta.chatDomain ?? target.category }
    );
  };


  const filteredAlerts = processedAlerts.filter(alert => {
    if (!fiscalAlerts && alert.category === 'fiscal') return false;
    if (!wasteAlerts && (alert.category === 'inventario' || alert.title.includes('Merma'))) return false;

    if (filterPriority !== 'all' && alert.priority !== filterPriority) return false;
    if (filterType !== 'all' && alert.type !== filterType) return false;
    return true;
  });


  return (
    <div className="space-y-6">
      {/* Header & Filters */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <h2 className="text-xl font-semibold text-foreground/80">
          Alertas Activas ({filteredAlerts.length})
        </h2>
        
        <div className="flex flex-wrap gap-2">
          <div className="flex bg-muted/50 p-1 rounded-lg">
            <Button 
              variant={filterPriority === 'all' ? 'secondary' : 'ghost'} 
              size="sm"
              onClick={() => setFilterPriority('all')}
            >
              Todas
            </Button>
            <Button 
              variant={filterPriority === 'high' ? 'secondary' : 'ghost'} 
              size="sm"
              onClick={() => setFilterPriority('high')}
            >
              Alta
            </Button>
            <Button 
              variant={filterPriority === 'medium' ? 'secondary' : 'ghost'} 
              size="sm"
              onClick={() => setFilterPriority('medium')}
            >
              Media
            </Button>
             <Button 
              variant={filterPriority === 'low' ? 'secondary' : 'ghost'} 
              size="sm"
              onClick={() => setFilterPriority('low')}
            >
              Baja
            </Button>
          </div>
        </div>
      </div>

      {/* List */}
      <div className="grid gap-4">
        {loading ? (
          <AlertsListSkeleton count={3} />
        ) : filteredAlerts.length > 0 ? (
          filteredAlerts.map(alert => (
            <AlertCard key={alert.id} alert={alert} onAction={handleAction} />
          ))
        ) : (
          <div className="text-center py-12 text-muted-foreground bg-muted/20 rounded-lg border border-dashed">
            <p>No hay alertas que coincidan con los filtros.</p>
          </div>
        )}
      </div>
    </div>
  );
}
