"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowLeft,
  BadgeCheck,
  CheckCircle2,
  Clock,
  LogOut,
  RefreshCw,
  Search,
  ShieldCheck,
  Users,
  XCircle,
} from "lucide-react";
import {
  getSalesRepConversions,
  type SalesRepConversionsResponse,
} from "@/lib/api";

interface StoredAdminUser {
  role?: string;
  is_staff?: boolean;
  is_superuser?: boolean;
  assigned_sales_rep_code?: string;
}

function formatStatusLabel(status: string): { label: string; className: string } {
  switch (status) {
    case "ACTIVE":
      return {
        label: "Activa",
        className: "bg-emerald-500/10 text-emerald-400 border-emerald-500/20",
      };
    case "ON_TRIAL":
      return {
        label: "Auditoría Inicial (Día 1-7)",
        className: "bg-violet-500/10 text-violet-300 border-violet-500/25",
      };
    case "CANCELLED":
    case "EXPIRED":
      return {
        label: status === "EXPIRED" ? "Expirada" : "Cancelada",
        className: "bg-red-500/10 text-red-400 border-red-500/20",
      };
    default:
      return {
        label: status || "Pendiente",
        className: "bg-zinc-800 text-zinc-400 border-zinc-700",
      };
  }
}

export default function SalesRepConversionsPage() {
  const [isAdmin] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    try {
      const raw = sessionStorage.getItem("admin_user");
      if (!raw) return false;
      const parsed = JSON.parse(raw) as StoredAdminUser;
      return (
        parsed.role === "ADMIN_SIMBIONTE" ||
        Boolean(parsed.is_staff) ||
        Boolean(parsed.is_superuser)
      );
    } catch {
      return false;
    }
  });
  const [repFilter, setRepFilter] = useState("");
  const [appliedRepFilter, setAppliedRepFilter] = useState("");
  const [data, setData] = useState<SalesRepConversionsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const requestIdRef = useRef(0);

  const loadConversions = useCallback(async () => {
    const requestId = ++requestIdRef.current;
    setLoading(true);
    setError(null);
    try {
      const response = await getSalesRepConversions(isAdmin ? appliedRepFilter : undefined);
      if (requestId === requestIdRef.current) {
        setData(response);
      }
    } catch {
      if (requestId === requestIdRef.current) {
        setError("No se pudieron cargar las conversiones comerciales.");
      }
    } finally {
      if (requestId === requestIdRef.current) {
        setLoading(false);
      }
    }
  }, [isAdmin, appliedRepFilter]);

  useEffect(() => {
    let ignore = false;
    const requestId = ++requestIdRef.current;

    async function fetchConversions() {
      setLoading(true);
      setError(null);
      try {
        const response = await getSalesRepConversions(isAdmin ? appliedRepFilter : undefined);
        if (!ignore && requestId === requestIdRef.current) {
          setData(response);
        }
      } catch {
        if (!ignore && requestId === requestIdRef.current) {
          setError("No se pudieron cargar las conversiones comerciales.");
        }
      } finally {
        if (!ignore && requestId === requestIdRef.current) {
          setLoading(false);
        }
      }
    }

    void fetchConversions();
    return () => {
      ignore = true;
    };
  }, [isAdmin, appliedRepFilter]);

  const handleLogout = () => {
    sessionStorage.removeItem("admin_access_token");
    sessionStorage.removeItem("admin_refresh_token");
    sessionStorage.removeItem("admin_user");
    window.dispatchEvent(new CustomEvent("admin:unauthorized"));
  };

  return (
    <div className="min-h-screen bg-[#050505] text-white font-sans selection:bg-yellow-500/30">
      <header className="border-b border-gray-800 bg-[#0a0a0a]/60 backdrop-blur-md sticky top-0 z-20">
        <div className="max-w-7xl mx-auto px-6 h-16 flex justify-between items-center gap-4">
          <div className="flex items-center gap-3 min-w-0">
            {isAdmin && (
              <Link
                href="/"
                className="text-gray-400 hover:text-white transition-colors"
                title="Volver al Panel CEO"
              >
                <ArrowLeft className="w-5 h-5" />
              </Link>
            )}
            <div className="bg-emerald-500/10 p-2 rounded-lg border border-emerald-500/20">
              <BadgeCheck className="w-5 h-5 text-emerald-400" />
            </div>
            <div className="min-w-0">
              <h1 className="text-base sm:text-lg font-bold tracking-tight text-gray-100 truncate">
                Portal Comercial <span className="text-emerald-400">Simbionte</span>
              </h1>
              <p className="text-[11px] text-gray-500 truncate">
                Liquidación y atribución anónima sin PII (Zero Trust / GDPR)
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3 shrink-0">
            {data?.sales_rep_code && (
              <span className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-zinc-900 border border-white/10 text-xs font-mono text-emerald-400">
                <ShieldCheck className="w-3.5 h-3.5" />
                {data.sales_rep_code}
              </span>
            )}
            <button
              type="button"
              onClick={() => void loadConversions()}
              className="p-2 rounded-lg bg-zinc-900 border border-white/10 text-gray-400 hover:text-white transition-colors"
              title="Actualizar"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
            </button>
            <button
              type="button"
              onClick={handleLogout}
              className="flex items-center gap-2 text-gray-400 hover:text-red-400 transition-colors text-xs font-bold uppercase tracking-wider"
            >
              <LogOut className="w-4 h-4" /> Salir
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-6 py-8 space-y-8">
        {error && (
          <div className="rounded-xl bg-red-500/10 border border-red-500/30 text-red-300 text-xs px-4 py-3">
            {error}
          </div>
        )}

        {isAdmin && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              setAppliedRepFilter(repFilter.trim());
            }}
            className="flex flex-wrap items-center gap-3 p-4 rounded-xl bg-[#111] border border-gray-800"
          >
            <div className="relative flex-1 min-w-[220px]">
              <Search className="w-4 h-4 text-gray-500 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={repFilter}
                onChange={(e) => setRepFilter(e.target.value)}
                placeholder="Filtrar liquidación por código comercial (ej. REP_BCN_01)..."
                className="w-full bg-gray-900 border border-gray-700 rounded-lg pl-9 pr-3 py-2 text-sm text-white focus:outline-none focus:border-emerald-500"
              />
            </div>
            <button
              type="submit"
              className="px-4 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-black text-xs font-bold uppercase tracking-wider transition-colors"
            >
              Filtrar Código
            </button>
            {appliedRepFilter && (
              <button
                type="button"
                onClick={() => {
                  setRepFilter("");
                  setAppliedRepFilter("");
                }}
                className="px-3 py-2 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-zinc-300 text-xs font-semibold"
              >
                Ver Todos
              </button>
            )}
          </form>
        )}

        <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="p-5 rounded-xl bg-[#111] border border-gray-800">
            <div className="flex justify-between items-start mb-3">
              <div className="p-2 rounded-lg bg-blue-500/10 text-blue-400">
                <Users className="w-5 h-5" />
              </div>
            </div>
            <p className="text-gray-500 text-xs uppercase tracking-wider font-medium">
              Total Referidos
            </p>
            <h2 className="text-2xl font-bold text-white mt-1">
              {data?.total_referred ?? 0}
            </h2>
          </div>

          <div className="p-5 rounded-xl bg-[#111] border border-gray-800">
            <div className="flex justify-between items-start mb-3">
              <div className="p-2 rounded-lg bg-violet-500/10 text-violet-400">
                <Clock className="w-5 h-5" />
              </div>
            </div>
            <p className="text-gray-500 text-xs uppercase tracking-wider font-medium">
              En Auditoría Inicial
            </p>
            <h2 className="text-2xl font-bold text-white mt-1">
              {data?.on_trial_count ?? 0}
            </h2>
          </div>

          <div className="p-5 rounded-xl bg-[#111] border border-gray-800">
            <div className="flex justify-between items-start mb-3">
              <div className="p-2 rounded-lg bg-emerald-500/10 text-emerald-400">
                <CheckCircle2 className="w-5 h-5" />
              </div>
            </div>
            <p className="text-gray-500 text-xs uppercase tracking-wider font-medium">
              Activos Pagados
            </p>
            <h2 className="text-2xl font-bold text-emerald-400 mt-1">
              {data?.active_paid_count ?? 0}
            </h2>
          </div>

          <div className="p-5 rounded-xl bg-[#111] border border-gray-800">
            <div className="flex justify-between items-start mb-3">
              <div className="p-2 rounded-lg bg-red-500/10 text-red-400">
                <XCircle className="w-5 h-5" />
              </div>
            </div>
            <p className="text-gray-500 text-xs uppercase tracking-wider font-medium">
              Cancelados / Expirados
            </p>
            <h2 className="text-2xl font-bold text-white mt-1">
              {data?.cancelled_count ?? 0}
            </h2>
          </div>
        </section>

        <section className="rounded-xl bg-[#111] border border-gray-800 overflow-hidden">
          <div className="p-6 border-b border-gray-800 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <div>
              <h3 className="text-lg font-bold text-gray-200 flex items-center gap-2">
                <Activity className="w-4 h-4 text-emerald-400" />
                Altas y Conversiones Atribuidas
              </h3>
              <p className="text-xs text-gray-500 mt-0.5">
                Identificadores anonimizados. Sin acceso a teléfonos, emails, CIFs ni datos bancarios.
              </p>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm text-gray-400">
              <thead className="bg-gray-900/50 text-gray-200 uppercase tracking-wider text-xs">
                <tr>
                  <th className="px-6 py-4 font-bold">Referencia Local</th>
                  <th className="px-6 py-4 font-bold">Plan</th>
                  <th className="px-6 py-4 font-bold">Estado</th>
                  <th className="px-6 py-4 font-bold">Pago Confirmado</th>
                  <th className="px-6 py-4 font-bold">Código</th>
                  <th className="px-6 py-4 font-bold text-right">Fecha Alta</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-800">
                {loading ? (
                  <tr>
                    <td colSpan={6} className="px-6 py-8 text-center text-gray-500 text-xs">
                      Cargando conversiones...
                    </td>
                  </tr>
                ) : !data || data.conversions.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-6 py-8 text-center text-gray-500 text-xs">
                      No hay conversiones atribuidas todavía.
                    </td>
                  </tr>
                ) : (
                  data.conversions.map((item) => {
                    const statusBadge = formatStatusLabel(item.subscription_status);
                    return (
                      <tr key={`${item.restaurant_ref}-${item.created_at}`} className="hover:bg-gray-800/30">
                        <td className="px-6 py-4 font-mono font-bold text-white">
                          {item.restaurant_ref}
                        </td>
                        <td className="px-6 py-4 text-xs text-gray-300">
                          {item.subscription_plan || "FREE"}
                        </td>
                        <td className="px-6 py-4">
                          <span
                            className={`inline-flex items-center px-2.5 py-1 rounded-md text-xs font-semibold border ${statusBadge.className}`}
                          >
                            {statusBadge.label}
                          </span>
                        </td>
                        <td className="px-6 py-4 text-xs">
                          {item.has_paid_subscription ? (
                            <span className="text-emerald-400 font-semibold">Sí</span>
                          ) : (
                            <span className="text-gray-500">No</span>
                          )}
                        </td>
                        <td className="px-6 py-4 font-mono text-xs text-gray-300">
                          {item.sales_rep_code}
                        </td>
                        <td className="px-6 py-4 text-right font-mono text-xs text-gray-400">
                          {new Date(item.created_at).toLocaleDateString("es-ES")}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </section>
      </main>
    </div>
  );
}
