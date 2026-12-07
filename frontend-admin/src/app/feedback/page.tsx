"use client";

import React, { useState, useEffect, useMemo } from 'react';
import {
  MessageSquare,
  Star,
  TrendingUp,
  Activity,
  Search,
  Smartphone,
  Calendar,
  Building2,
  MapPin,
} from 'lucide-react';
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Cell,
} from 'recharts';
import { apiClient } from '@/lib/api';
import Link from 'next/link';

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

type FeedbackTab = 'app_beta' | 'sandbox';

interface SandboxFeedbackItem {
  id: number;
  rating: number;
  feedback_text?: string;
  whatsapp?: string;
  created_at: string;
}

interface AppUserFeedbackItem {
  id: number;
  user_email?: string;
  restaurant_name?: string;
  rating: number;
  message?: string;
  whatsapp?: string;
  page_path?: string;
  created_at: string;
}

interface NormalizedFeedback {
  id: number;
  rating: number;
  text: string;
  whatsapp: string;
  created_at: string;
  user_email?: string;
  restaurant_name?: string;
  page_path?: string;
}

function computeStats(items: NormalizedFeedback[]) {
  const total = items.length;
  let sum = 0;
  let promoters = 0;
  let detractors = 0;
  const counts: Record<1 | 2 | 3 | 4 | 5, number> = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 };

  items.forEach((f) => {
    sum += f.rating;
    if (f.rating in counts) {
      counts[f.rating as 1 | 2 | 3 | 4 | 5] += 1;
    }
    if (f.rating >= 4) promoters++;
    if (f.rating <= 2) detractors++;
  });

  return {
    kpis: {
      total,
      average: total > 0 ? sum / total : 0,
      promoters,
      detractors,
    },
    chartData: [
      { rating: '5 Estrellas', count: counts[5] },
      { rating: '4 Estrellas', count: counts[4] },
      { rating: '3 Estrellas', count: counts[3] },
      { rating: '2 Estrellas', count: counts[2] },
      { rating: '1 Estrella', count: counts[1] },
    ],
  };
}

export default function FeedbackDashboard() {
  const [activeTab, setActiveTab] = useState<FeedbackTab>('app_beta');
  const [appFeedbacks, setAppFeedbacks] = useState<NormalizedFeedback[]>([]);
  const [sandboxFeedbacks, setSandboxFeedbacks] = useState<NormalizedFeedback[]>([]);
  const [searchTerm, setSearchTerm] = useState('');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    const loadFeedback = async () => {
      try {
        const [appRes, sandboxRes] = await Promise.all([
          apiClient.get<AppUserFeedbackItem[]>('/admin/user-feedback/'),
          apiClient.get<SandboxFeedbackItem[]>('/feedback/'),
        ]);
        if (cancelled) return;

        setError(null);

        const appRows = Array.isArray(appRes.data) ? appRes.data : [];
        setAppFeedbacks(
          appRows.map((item) => ({
            id: item.id,
            rating: item.rating,
            text: item.message || '',
            whatsapp: item.whatsapp || '',
            created_at: item.created_at,
            user_email: item.user_email || '',
            restaurant_name: item.restaurant_name || '',
            page_path: item.page_path || '',
          }))
        );

        const sandboxRows = Array.isArray(sandboxRes.data) ? sandboxRes.data : [];
        setSandboxFeedbacks(
          sandboxRows.map((item) => ({
            id: item.id,
            rating: item.rating,
            text: item.feedback_text || '',
            whatsapp: item.whatsapp || '',
            created_at: item.created_at,
          }))
        );
      } catch {
        if (!cancelled) {
          setError("Error al sincronizar feedback desde el servidor");
        }
      }
    };

    void loadFeedback();
    const interval = setInterval(() => {
      void loadFeedback();
    }, 30000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, []);

  const currentItems = activeTab === 'app_beta' ? appFeedbacks : sandboxFeedbacks;
  const { kpis, chartData } = useMemo(() => computeStats(currentItems), [currentItems]);

  const filteredFeedbacks = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    if (!q) return currentItems;
    return currentItems.filter((f) =>
      f.text.toLowerCase().includes(q) ||
      f.whatsapp.toLowerCase().includes(q) ||
      (f.restaurant_name || '').toLowerCase().includes(q) ||
      (f.user_email || '').toLowerCase().includes(q) ||
      (f.page_path || '').toLowerCase().includes(q)
    );
  }, [currentItems, searchTerm]);

  return (
    <div className="min-h-screen bg-[#050505] text-white font-sans selection:bg-purple-500/30">
      {/* --- TOP BAR --- */}
      <header className="border-b border-gray-800 bg-[#0a0a0a]/50 backdrop-blur-md sticky top-0 z-20">
        <div className="max-w-7xl mx-auto px-6 h-16 flex justify-between items-center">
          <div className="flex items-center gap-3">
            <Link href="/" className="bg-gray-800 p-2 rounded-lg border border-gray-700 hover:bg-gray-700 transition">
              <span className="text-gray-400 font-bold text-xs">← VOLVER</span>
            </Link>
            <div className="bg-purple-500/10 p-2 rounded-lg border border-purple-500/20">
              <MessageSquare className="w-5 h-5 text-purple-500" />
            </div>
            <h1 className="text-lg font-bold tracking-tight text-gray-200">
              Simbionte <span className="text-purple-500">Feedback Hub</span>
            </h1>
          </div>

          <div className="flex items-center gap-4">
            <span className="text-xs font-mono text-gray-500">v1.1 (Beta Voice Unificado)</span>
          </div>
        </div>
      </header>
      {error && (
        <div className="bg-red-500/10 border-b border-red-500/30 text-red-400 text-xs px-6 py-2 text-center">
          {error}
        </div>
      )}

      <main className="max-w-7xl mx-auto px-6 py-8 space-y-8">
        {/* --- TABS --- */}
        <div className="inline-flex p-1 rounded-xl bg-[#111] border border-gray-800">
          <button
            type="button"
            onClick={() => setActiveTab('app_beta')}
            className={`px-4 py-2 rounded-lg text-sm font-semibold transition ${
              activeTab === 'app_beta'
                ? 'bg-purple-600 text-white shadow'
                : 'text-gray-400 hover:text-white'
            }`}
          >
            Clientes Beta (App) ({appFeedbacks.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('sandbox')}
            className={`px-4 py-2 rounded-lg text-sm font-semibold transition ${
              activeTab === 'sandbox'
                ? 'bg-purple-600 text-white shadow'
                : 'text-gray-400 hover:text-white'
            }`}
          >
            Simulador (Sandbox) ({sandboxFeedbacks.length})
          </button>
        </div>

        {/* --- KPI CARDS --- */}
        <section className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="p-5 rounded-xl bg-[#111] border border-gray-800">
            <div className="flex justify-between items-start mb-4">
              <div className="p-2 rounded-lg bg-gray-900 text-purple-400">
                <MessageSquare className="w-5 h-5" />
              </div>
            </div>
            <p className="text-gray-500 text-xs uppercase tracking-wider font-medium">Total Feedbacks</p>
            <h3 className="text-2xl font-bold text-white mt-1">{kpis.total}</h3>
          </div>

          <div className="p-5 rounded-xl bg-[#111] border border-gray-800">
            <div className="flex justify-between items-start mb-4">
              <div className="p-2 rounded-lg bg-gray-900 text-yellow-400">
                <Star className="w-5 h-5" />
              </div>
            </div>
            <p className="text-gray-500 text-xs uppercase tracking-wider font-medium">Rating Promedio</p>
            <h3 className="text-2xl font-bold text-white mt-1">{kpis.average.toFixed(1)} / 5.0</h3>
          </div>

          <div className="p-5 rounded-xl bg-[#111] border border-gray-800">
            <div className="flex justify-between items-start mb-4">
              <div className="p-2 rounded-lg bg-gray-900 text-green-400">
                <TrendingUp className="w-5 h-5" />
              </div>
            </div>
            <p className="text-gray-500 text-xs uppercase tracking-wider font-medium">Promotores (4-5★)</p>
            <h3 className="text-2xl font-bold text-white mt-1">{kpis.promoters}</h3>
          </div>

          <div className="p-5 rounded-xl bg-[#111] border border-gray-800">
            <div className="flex justify-between items-start mb-4">
              <div className="p-2 rounded-lg bg-gray-900 text-red-400">
                <Activity className="w-5 h-5" />
              </div>
            </div>
            <p className="text-gray-500 text-xs uppercase tracking-wider font-medium">Detractores (1-2★)</p>
            <h3 className="text-2xl font-bold text-white mt-1">{kpis.detractors}</h3>
          </div>
        </section>

        {/* --- GRÁFICOS --- */}
        <section className="grid grid-cols-1 gap-6">
          <div className="p-6 rounded-xl bg-[#111] border border-gray-800">
            <div className="flex justify-between items-center mb-6">
              <div>
                <h3 className="text-lg font-bold text-gray-200">Distribución de Ratings</h3>
                <p className="text-sm text-gray-500">
                  {activeTab === 'app_beta'
                    ? 'Valoraciones enviadas desde la App Beta'
                    : 'Valoraciones recogidas en el Simulador Sandbox'}
                </p>
              </div>
            </div>

            <div className="h-[250px] w-full mt-4">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} layout="vertical" margin={{ top: 5, right: 30, left: 20, bottom: 5 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#222" horizontal={true} vertical={false} />
                  <XAxis type="number" stroke="#555" tick={{ fontSize: 12 }} />
                  <YAxis dataKey="rating" type="category" stroke="#555" tick={{ fontSize: 12 }} width={80} />
                  <Tooltip
                    contentStyle={{ backgroundColor: '#000', borderColor: '#333', color: '#fff' }}
                    itemStyle={{ color: '#a855f7' }}
                    cursor={{ fill: '#222' }}
                  />
                  <Bar dataKey="count" fill="#a855f7" radius={[0, 4, 4, 0]}>
                    {chartData.map((entry, index) => (
                      <Cell key={`cell-${index}`} fill={index < 2 ? '#a855f7' : index === 2 ? '#6b7280' : '#ef4444'} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </section>

        {/* --- TABLE --- */}
        <section className="rounded-xl bg-[#111] border border-gray-800 overflow-hidden">
          <div className="p-6 border-b border-gray-800 flex flex-col md:flex-row justify-between md:items-center gap-4">
            <div>
              <h3 className="text-lg font-bold text-gray-200">Comentarios Recientes</h3>
              <p className="text-sm text-gray-500">
                {activeTab === 'app_beta'
                  ? 'Feedback de clientes Beta con restaurante y pantalla de origen'
                  : 'Feedback recogido del widget del simulador'}
              </p>
            </div>

            <div className="relative">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-500" />
              <input
                type="text"
                placeholder="Buscar comentarios, local o ruta..."
                className="pl-10 pr-4 py-2 bg-gray-900 border border-gray-700 rounded-lg text-sm text-white focus:outline-none focus:border-purple-500 w-full md:w-72"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
              />
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm text-gray-400">
              <thead className="bg-gray-900/50 text-gray-200 uppercase tracking-wider text-xs">
                <tr>
                  <th className="px-6 py-4 font-bold">RATING</th>
                  {activeTab === 'app_beta' && (
                    <th className="px-6 py-4 font-bold">RESTAURANTE / USUARIO</th>
                  )}
                  <th className="px-6 py-4 font-bold">COMENTARIO</th>
                  {activeTab === 'app_beta' && (
                    <th className="px-6 py-4 font-bold">PANTALLA</th>
                  )}
                  <th className="px-6 py-4 font-bold">CONTACTO (WHATSAPP)</th>
                  <th className="px-6 py-4 font-bold">FECHA</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-800">
                {filteredFeedbacks.length === 0 ? (
                  <tr>
                    <td colSpan={activeTab === 'app_beta' ? 6 : 4} className="px-6 py-8 text-center text-gray-500">
                      No hay comentarios disponibles aún.
                    </td>
                  </tr>
                ) : filteredFeedbacks.map((f) => (
                  <tr key={f.id} className="hover:bg-gray-800/30 transition-colors group">
                    <td className="px-6 py-4">
                      <div className="flex items-center gap-1">
                        <span className="font-bold text-white text-lg">{f.rating}</span>
                        <Star className={`w-4 h-4 ${f.rating >= 4 ? 'text-yellow-400 fill-yellow-400' : f.rating === 3 ? 'text-gray-400 fill-gray-400' : 'text-red-400 fill-red-400'}`} />
                      </div>
                    </td>
                    {activeTab === 'app_beta' && (
                      <td className="px-6 py-4">
                        <div className="flex flex-col gap-0.5">
                          <span className="inline-flex items-center gap-1.5 text-white font-medium">
                            <Building2 className="w-3.5 h-3.5 text-purple-400" />
                            {f.restaurant_name || 'Sin restaurante'}
                          </span>
                          <span className="text-xs text-gray-500 font-mono">{f.user_email || '—'}</span>
                        </div>
                      </td>
                    )}
                    <td className="px-6 py-4 text-white max-w-md">
                      <p className="truncate hover:whitespace-normal hover:break-words transition-all duration-300">
                        {f.text}
                      </p>
                    </td>
                    {activeTab === 'app_beta' && (
                      <td className="px-6 py-4">
                        <span className="inline-flex items-center gap-1 text-xs font-mono text-gray-300 bg-gray-900 border border-gray-800 px-2.5 py-1 rounded">
                          <MapPin className="w-3 h-3 text-purple-400" />
                          {f.page_path || '/'}
                        </span>
                      </td>
                    )}
                    <td className="px-6 py-4">
                      {f.whatsapp ? (
                        <div className="flex items-center gap-2 text-green-400 bg-green-500/10 px-3 py-1.5 rounded w-max border border-green-500/20">
                          <Smartphone className="w-4 h-4" />
                          <span className="font-mono">{f.whatsapp}</span>
                        </div>
                      ) : (
                        <span className="text-gray-600 italic">Anónimo</span>
                      )}
                    </td>
                    <td className="px-6 py-4 font-mono text-xs flex items-center gap-2">
                      <Calendar className="w-4 h-4 text-gray-500" />
                      {formatRelativeDate(f.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </main>
    </div>
  );
}
