import { useEffect, useState } from 'react';
import { AlertCard } from './AlertCard';
import { AlertPriority, AlertType } from '../types';
import { Button } from '@/components/ui/button';
import { Loader2 } from 'lucide-react';


import { useConfigStore } from '@/stores/useConfigStore';
import { toast } from 'sonner';

interface RawAlert {
  id: number | string;
  type: string;
  description: string;
  severity: string;
  created_at: string;
}

export function AlertsList() {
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
      const mockAlerts: RawAlert[] = [
          { id: 1, type: 'FRAUD_DETECTED', description: 'Transacción inusual en TPV 1 a las 03:00 AM', severity: 'CRITICAL', created_at: new Date().toISOString() },
          { id: 2, type: 'MERMA_RISK', description: 'Proyección de merma: 20kg Limones en 48h', severity: 'MEDIUM', created_at: new Date().toISOString() },
          { id: 3, type: 'PRICE_SPIKE', description: 'Proveedor "Distribuciones Paco" aumentó tarifa un 12%', severity: 'LOW', created_at: new Date().toISOString() }
      ];
      setAlerts(mockAlerts);
    } catch {
      toast.error("Error al cargar alertas del simulador");
    } finally {
      setLoading(false);
    }
  };

  const handleAction = async (id: string, action: 'accept' | 'dismiss') => {
    if (action === 'dismiss') {
      try {
        await new Promise(r => setTimeout(r, 600)); // fake delay
        setAlerts(prev => prev.filter(a => String(a.id) !== id));
      } catch {
        toast.error("No se pudo descartar la alerta simulada");
      }
    }
  };

  // Map backend severity to frontend priority
  const mapSeverity = (severity: string): AlertPriority => {
    switch(severity) {
      case 'CRITICAL': return 'high';
      case 'MEDIUM': return 'medium';
      case 'LOW': 
      default: return 'low';
    }
  };

  // Map backend type to frontend type-category
  const mapType = (type: string) => {
    switch(type) {
      case 'FRAUD_DETECTED': return { title: 'Fraude Detectado', type: 'risk' as AlertType, category: 'fiscal' as const, amount: -150, action: 'Revisar' };
      case 'MERMA_RISK': return { title: 'Riesgo de Merma', type: 'warning' as AlertType, category: 'inventario' as const, amount: -50, action: 'Ver Inventario' };
      case 'PRICE_SPIKE': return { title: 'Subida de Precio', type: 'warning' as AlertType, category: 'costes' as const, amount: -85, action: 'Ver Proveedor' };
      default: return { title: 'Notificación', type: 'warning' as AlertType, category: 'costes' as const, amount: 0, action: 'Ver' };
    }
  };

  const processedAlerts = alerts.map(a => {
    const meta = mapType(a.type);
    return {
      id: String(a.id),
      title: meta.title,
      description: a.description,
      priority: mapSeverity(a.severity),
      type: meta.type,
      category: meta.category,
      amount: meta.amount,
      currency: '€',
      actionLabel: meta.action,
      date: new Date(a.created_at).toLocaleDateString('es-ES')
    };
  });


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
          <div className="flex justify-center py-12">
            <Loader2 className="w-8 h-8 animate-spin text-primary" />
          </div>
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
