"use client";

import React, { useState, useEffect } from 'react';
import { 
  Users, 
  CreditCard, 
  TrendingUp, 
  Activity, 
  Search, 
  CheckCircle, 
  XCircle,
  MoreVertical,
  Download,
  LogOut
} from 'lucide-react';
import { 
  LineChart, 
  Line, 
  XAxis, 
  YAxis, 
  CartesianGrid, 
  Tooltip, 
  ResponsiveContainer
} from 'recharts';
import {
  apiClient,
  type AdminTelemetrySummary,
  type BetaCohortSummary,
} from '@/lib/api';
import Link from 'next/link';

interface RevenuePoint {
  name: string;
  mrr: number;
}

function formatRelativeDate(isoDateString: string) {
  if (!isoDateString) return "";
  const date = new Date(isoDateString);
  const now = new Date();
  const diffTime = Math.abs(now.getTime() - date.getTime());
  const diffDays = Math.floor(diffTime / (1000 * 60 * 60 * 24));
  
  if (diffDays === 0) {
    return `Hoy, ${date.getHours().toString().padStart(2, '0')}:${date.getMinutes().toString().padStart(2, '0')}`;
  } else if (diffDays === 1) {
    return `Ayer, ${date.getHours().toString().padStart(2, '0')}:${date.getMinutes().toString().padStart(2, '0')}`;
  } else {
    return `Hace ${diffDays} días`;
  }
}

interface AdminUser {
  id: string | number;
  restaurant_name: string;
  plan_name?: string;
  status: string;
  created_at: string;
}

interface RawAdminUser {
  id: string | number;
  restaurant_name?: string;
  restaurant?: string;
  plan_name?: string;
  plan?: string;
  status?: string;
  created_at?: string;
}

function normalizeAdminUsers(rows: RawAdminUser[]): AdminUser[] {
  return rows.map((row) => ({
    id: row.id,
    restaurant_name: row.restaurant_name ?? row.restaurant ?? '',
    plan_name: row.plan_name ?? row.plan ?? 'Sandbox',
    status: row.status ?? '',
    created_at: row.created_at ?? '',
  }));
}

function sanitizeCsvCell(value: unknown): string {
  const raw = String(value ?? '');
  const neutralized = /^[=+\-@\t\r]/.test(raw) ? `'${raw}` : raw;
  return `"${neutralized.replace(/"/g, '""')}"`;
}

export default function CEO_Dashboard() {
  const [searchTerm, setSearchTerm] = useState('');
  const [kpiData, setKpiData] = useState([
    { title: 'MRR Actual', value: '0€', change: '—', icon: CreditCard, color: 'text-yellow-400' },
    { title: 'Usuarios Activos', value: '0', change: '—', icon: Users, color: 'text-blue-400' },
    { title: 'Churn Rate', value: '0%', change: '—', icon: Activity, color: 'text-red-400' },
    { title: 'LTV Promedio', value: 'N/A', change: '—', icon: TrendingUp, color: 'text-green-400' },
  ]);
  const [telemetry, setTelemetry] = useState<AdminTelemetrySummary | null>(null);
  const [betaCohort, setBetaCohort] = useState<BetaCohortSummary | null>(null);
  const [revenueSeries, setRevenueSeries] = useState<RevenuePoint[]>([]);
  const [recentUsers, setRecentUsers] = useState<AdminUser[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [isSalesRepSession] = useState<boolean>(() => {
    if (typeof window === 'undefined') return false;
    try {
      const raw = sessionStorage.getItem('admin_user');
      if (!raw) return false;
      const parsed = JSON.parse(raw) as { role?: string; is_staff?: boolean; is_superuser?: boolean };
      return (
        parsed.role === 'SALES_REP' &&
        !parsed.is_staff &&
        !parsed.is_superuser
      );
    } catch {
      return false;
    }
  });

  const handleLogout = () => {
    sessionStorage.removeItem('admin_access_token');
    sessionStorage.removeItem('admin_refresh_token');
    sessionStorage.removeItem('admin_user');
    window.dispatchEvent(new CustomEvent('admin:unauthorized'));
  };

  useEffect(() => {
    if (isSalesRepSession) return;
    let ignore = false;

    const load = async () => {
      try {
        const statsRes = await apiClient.get('/admin/stats/');
        if (ignore) return;
        setError(null);
        const data = statsRes.data;
        if (data?.kpis) {
          setKpiData([
            { title: 'MRR Actual', value: `${data.kpis.mrr_actual}€`, change: data.kpis.mrr_change ?? '—', icon: CreditCard, color: 'text-yellow-400' },
            { title: 'Usuarios Activos', value: `${data.kpis.usuarios_activos}`, change: data.kpis.users_change ?? '—', icon: Users, color: 'text-blue-400' },
            { title: 'Churn Rate', value: `${data.kpis.churn_rate}`, change: data.kpis.churn_change ?? '—', icon: Activity, color: 'text-red-400' },
            { title: 'LTV Promedio', value: `${data.kpis.ltv_promedio}`, change: data.kpis.ltv_change ?? '—', icon: TrendingUp, color: 'text-green-400' },
          ]);
        }
        setTelemetry(data?.telemetry ?? null);
        setBetaCohort(data?.beta_cohort_summary ?? null);
        const rawSeries = data?.revenue_series ?? data?.revenue_history;
        setRevenueSeries(Array.isArray(rawSeries) ? rawSeries : []);

        if (Array.isArray(data?.recent_users)) {
          setRecentUsers(normalizeAdminUsers(data.recent_users as RawAdminUser[]));
        } else {
          const usersRes = await apiClient.get('/admin/users/');
          if (!ignore && Array.isArray(usersRes.data)) {
            setRecentUsers(normalizeAdminUsers(usersRes.data as RawAdminUser[]));
          }
        }
      } catch {
        if (!ignore) {
          setError("Error al sincronizar métricas de administración con el servidor");
        }
      }
    };

    void load();
    const interval = setInterval(() => {
      void load();
    }, 30000);
    return () => {
      ignore = true;
      clearInterval(interval);
    };
  }, [isSalesRepSession]);

  if (isSalesRepSession) {
    return null;
  }

  const filteredUsers = recentUsers.filter((user) =>
    (user.restaurant_name?.toLowerCase() ?? '').includes(searchTerm.toLowerCase())
  );

  const handleExportCsv = () => {
    const rows: string[] = [
      ['Sección', 'Nombre / Métrica', 'Valor / Plan', 'Variación / Estado', 'Fecha Alta'].map(sanitizeCsvCell).join(','),
      ...kpiData.map((kpi) =>
        ['KPI', kpi.title, kpi.value, kpi.change, ''].map(sanitizeCsvCell).join(',')
      ),
      ...filteredUsers.map((user) =>
        ['Usuario', user.restaurant_name, user.plan_name ?? 'Sandbox', user.status, user.created_at]
          .map(sanitizeCsvCell)
          .join(',')
      ),
    ];

    const blob = new Blob([`\uFEFF${rows.join('\n')}`], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    const dateStamp = new Date().toISOString().split('T')[0];
    link.href = url;
    link.setAttribute('download', `simbionte-ceo-report-${dateStamp}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  return (
    <div className="min-h-screen bg-[#050505] text-white font-sans selection:bg-yellow-500/30">
      
      {/* --- TOP BAR (GOD MODE) --- */}
      <header className="border-b border-gray-800 bg-[#0a0a0a]/50 backdrop-blur-md sticky top-0 z-20">
        <div className="max-w-7xl mx-auto px-6 h-16 flex justify-between items-center">
          <div className="flex items-center gap-3">
            <div className="bg-yellow-500/10 p-2 rounded-lg border border-yellow-500/20">
              <Activity className="w-5 h-5 text-yellow-500" />
            </div>
            <h1 className="text-lg font-bold tracking-tight text-gray-200">
              Simbionte <span className="text-yellow-500">CEO</span>
            </h1>
          </div>
          
          <div className="flex items-center gap-4">
            <Link href="/leads/manage" className="hidden md:flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-yellow-300 bg-yellow-500/10 px-3 py-1.5 rounded-lg border border-yellow-500/20 hover:bg-yellow-500/20 transition-colors">
              Gestión Beta
            </Link>
            <Link href="/sales-rep" className="hidden md:flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-emerald-400 bg-emerald-500/10 px-3 py-1.5 rounded-lg border border-emerald-500/20 hover:bg-emerald-500/20 transition-colors">
              Liquidación Comercial
            </Link>
            <Link href="/feedback" className="hidden md:flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-purple-400 bg-purple-500/10 px-3 py-1.5 rounded-lg border border-purple-500/20 hover:bg-purple-500/20 transition-colors">
              Feedback Beta
            </Link>
            <span className="text-xs font-mono text-gray-500">v1.0.4 (Prod)</span>
            <button 
              onClick={handleLogout}
              className="flex items-center gap-2 text-gray-500 hover:text-red-500 transition-colors text-xs font-bold uppercase tracking-wider"
            >
              <LogOut className="w-4 h-4" /> Salir
            </button>
            <div className="h-8 w-8 rounded-full bg-gradient-to-tr from-yellow-600 to-yellow-400 border-2 border-[#050505]"></div>
          </div>
        </div>
      </header>
      {error && (
        <div className="bg-red-500/10 border-b border-red-500/30 text-red-400 text-xs px-6 py-2 text-center">
          {error}
        </div>
      )}

      <main className="max-w-7xl mx-auto px-6 py-8 space-y-8">
        
        {/* --- KPI CARDS --- */}
        <section className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
          {kpiData.map((kpi, idx) => (
            <div key={idx} className="p-5 rounded-xl bg-[#111] border border-gray-800 hover:border-gray-700 transition-colors">
              <div className="flex justify-between items-start mb-4">
                <div className={`p-2 rounded-lg bg-gray-900 ${kpi.color}`}>
                  <kpi.icon className="w-5 h-5" />
                </div>
                <span className="text-xs font-bold px-2 py-1 rounded bg-gray-900 text-green-400">
                  {kpi.change}
                </span>
              </div>
              <p className="text-gray-500 text-xs uppercase tracking-wider font-medium">{kpi.title}</p>
              <h3 className="text-2xl font-bold text-white mt-1">{kpi.value}</h3>
            </div>
          ))}
        </section>

        {/* --- GRÁFICOS (VISUALIZACIÓN DE CRECIMIENTO) --- */}
        <section className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          
          {/* Gráfico Principal: MRR Growth */}
          <div className="lg:col-span-2 p-6 rounded-xl bg-[#111] border border-gray-800">
            <div className="flex justify-between items-center mb-6">
              <div>
                <h3 className="text-lg font-bold text-gray-200">Crecimiento MRR</h3>
                <p className="text-sm text-gray-500">Ingresos Recurrentes Mensuales (Neto)</p>
              </div>
              <button
                type="button"
                onClick={handleExportCsv}
                className="text-xs flex items-center gap-1 text-gray-400 hover:text-white transition-colors cursor-pointer"
              >
                <Download className="w-4 h-4" /> Exportar CSV
              </button>
            </div>
            
            <div className="h-[300px] w-full">
              {revenueSeries.length > 0 ? (
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={revenueSeries}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#222" vertical={false} />
                    <XAxis dataKey="name" stroke="#555" tick={{fontSize: 12}} />
                    <YAxis stroke="#555" tick={{fontSize: 12}} tickFormatter={(value) => `${value}€`} />
                    <Tooltip 
                      contentStyle={{ backgroundColor: '#000', borderColor: '#333', color: '#fff' }}
                      itemStyle={{ color: '#fbbf24' }}
                      formatter={(value) => [`${value}€`, 'MRR']}
                    />
                    <Line 
                      type="monotone" 
                      dataKey="mrr" 
                      stroke="#fbbf24" 
                      strokeWidth={3} 
                      dot={{fill: '#fbbf24', r: 4}} 
                      activeDot={{r: 8, strokeWidth: 0}}
                    />
                  </LineChart>
                </ResponsiveContainer>
              ) : (
                <div className="h-full w-full flex flex-col items-center justify-center rounded-lg border border-dashed border-gray-800 bg-black/20 text-center px-4">
                  <p className="text-sm font-medium text-gray-400">
                    Serie histórica de MRR no disponible
                  </p>
                  <p className="text-xs text-gray-600 mt-1">
                    Sin serie histórica en vivo desde el servidor de administración.
                  </p>
                </div>
              )}
            </div>
          </div>

          {/* Gráfico Secundario: Telemetría IA + Cohorte Beta Cerrada */}
          <div className="p-6 rounded-xl bg-[#111] border border-gray-800 space-y-4">
            <div>
              <h3 className="text-lg font-bold text-gray-200">Telemetría IA &amp; Cohorte Beta</h3>
              <p className="text-xs text-gray-500 mt-0.5">
                {telemetry
                  ? `${telemetry.ai_calls_month} llamadas IA este mes · Cache Hit ${telemetry.cache_hit_rate_pct}%`
                  : 'Cargando telemetría...'}
              </p>
            </div>

            <div className="space-y-2.5">
              <div className="flex items-center justify-between p-3 rounded-lg bg-yellow-500/10 border border-yellow-500/20">
                <span className="text-xs font-medium text-yellow-200">
                  Locales Beta Activos
                </span>
                <span className="text-base font-bold text-white font-mono">
                  {betaCohort ? `${betaCohort.active_beta_locals} / ${betaCohort.total_beta_locals}` : '—'}
                </span>
              </div>

              <div className="flex items-center justify-between p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/20">
                <span className="text-xs font-medium text-emerald-200">
                  Gasto IA Mes vs Techo
                </span>
                <span className="text-sm font-bold text-white font-mono">
                  {telemetry
                    ? `${telemetry.ai_cost_eur_month.toFixed(2)} € / ${telemetry.global_ai_cap_eur.toFixed(0)} € (${telemetry.global_ai_cap_pct}%)`
                    : '—'}
                </span>
              </div>

              <div className="flex items-center justify-between p-3 rounded-lg bg-red-500/10 border border-red-500/20">
                <span className="text-xs font-medium text-red-200">Errores OCR (7 días)</span>
                <span className="text-base font-bold text-white font-mono">
                  {telemetry?.ocr_errors_7d ?? '—'}
                </span>
              </div>

              <div className="flex items-center justify-between p-3 rounded-lg bg-amber-500/10 border border-amber-500/20">
                <span className="text-xs font-medium text-amber-200">
                  Pendientes Consentimiento Legal / Expirando &le;15d
                </span>
                <span className="text-sm font-bold text-white font-mono">
                  {betaCohort
                    ? `${betaCohort.pending_legal_consent} / ${betaCohort.expiring_soon_15d}`
                    : '—'}
                </span>
              </div>
            </div>

            <div className="pt-3 border-t border-gray-800 flex items-center justify-between text-xs text-gray-500">
              <span>Latencia media IA:</span>
              <span className="text-green-400 font-mono font-bold">
                {telemetry?.ai_avg_response_time ?? '0 ms'}
              </span>
            </div>
          </div>
        </section>

        {/* --- TABLE --- */}
        <section className="rounded-xl bg-[#111] border border-gray-800 overflow-hidden">
          <div className="p-6 border-b border-gray-800 flex flex-col md:flex-row justify-between md:items-center gap-4">
            <div>
              <h3 className="text-lg font-bold text-gray-200">Usuarios Recientes</h3>
              <p className="text-sm text-gray-500">Gestión de suscripciones y estados</p>
            </div>
            
            <div className="relative">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-500" />
              <input 
                type="text" 
                placeholder="Buscar restaurante..." 
                className="pl-10 pr-4 py-2 bg-gray-900 border border-gray-700 rounded-lg text-sm text-white focus:outline-none focus:border-yellow-500 w-full md:w-64"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
              />
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm text-gray-400">
              <thead className="bg-gray-900/50 text-gray-200 uppercase tracking-wider text-xs">
                <tr>
                  <th className="px-6 py-4 font-bold">RESTAURANTE</th>
                  <th className="px-6 py-4 font-bold">PLAN ACTUAL</th>
                  <th className="px-6 py-4 font-bold">ESTADO</th>
                  <th className="px-6 py-4 font-bold">ÚLTIMA ACTIVIDAD</th>
                  <th className="px-6 py-4 text-right">ACCIONES</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-800">
                {filteredUsers.map((user) => (
                  <tr key={user.id} className="hover:bg-gray-800/30 transition-colors group">
                    <td className="px-6 py-4 font-bold text-white">
                      {user.restaurant_name}
                    </td>
                    <td className="px-6 py-4">
                      <span className={`inline-flex items-center px-2 py-1 rounded text-xs font-medium border
                        ${user.plan_name?.includes('Operaciones') || user.plan_name?.includes('Grupos') ? 'bg-purple-500/10 text-purple-400 border-purple-500/20' : 
                          user.plan_name?.includes('PRO') ? 'bg-blue-500/10 text-blue-400 border-blue-500/20' : 
                          'bg-gray-800 text-gray-400 border-gray-700'
                        }
                      `}>
                        {user.plan_name}
                      </span>
                    </td>
                    <td className="px-6 py-4">
                      <div className="flex items-center gap-2">
                        {user.status === 'ACTIVE' && <CheckCircle className="w-4 h-4 text-green-500" />}
                        {(user.status === 'TRIAL' || user.status === 'BETA_FOUNDER') && (
                          <Activity className="w-4 h-4 text-yellow-500" />
                        )}
                        {(user.status === 'CANCELED' || user.status === 'EXPIRED') && (
                          <XCircle className="w-4 h-4 text-red-500" />
                        )}
                        <span className={`font-medium ${
                          user.status === 'ACTIVE' ? 'text-green-400' : 
                          user.status === 'BETA_FOUNDER' ? 'text-yellow-300' :
                          user.status === 'TRIAL' ? 'text-yellow-400' : 
                          'text-red-400'
                        }`}>
                          {user.status === 'ACTIVE'
                            ? 'Active'
                            : user.status === 'BETA_FOUNDER'
                              ? 'Beta 60d'
                              : user.status === 'TRIAL'
                                ? 'Trial'
                                : user.status === 'EXPIRED'
                                  ? 'Expired'
                                  : 'Canceled'}
                        </span>
                      </div>
                    </td>
                    <td className="px-6 py-4 font-mono text-xs">{formatRelativeDate(user.created_at)}</td>
                    <td className="px-6 py-4 text-right">
                      <Link href="/leads/manage" className="inline-block p-2 hover:bg-gray-700 rounded text-gray-500 hover:text-white transition-colors cursor-pointer">
                        <MoreVertical className="w-4 h-4" />
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="p-4 border-t border-gray-800 bg-gray-900/30 text-center">
            <Link href="/leads/manage" className="text-xs text-gray-500 hover:text-white font-medium transition-colors cursor-pointer">
              Ver todos los usuarios →
            </Link>
          </div>
        </section>

      </main>
    </div>
  );
}
