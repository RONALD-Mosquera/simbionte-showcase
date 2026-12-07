"use client";

import React, { useState, useEffect, useCallback } from 'react';
import {
  Activity,
  Search,
  CheckCircle,
  XCircle,
  Plus,
  Trash2,
  Edit2,
  X,
  ArrowLeft,
  LogOut,
  Copy,
  ShieldCheck,
  ShieldAlert,
  AlertTriangle,
  Sparkles,
  Power,
} from 'lucide-react';
import { apiClient, type AdminRestaurantItem } from '@/lib/api';
import { toast } from '@/lib/toast';
import Link from 'next/link';

interface AddFormState {
  restaurant_name: string;
  contact_name: string;
  email: string;
  tax_id: string;
  phone: string;
  subscription_status: 'BETA_FOUNDER' | 'TRIAL' | 'ACTIVE' | 'FREE';
  beta_days: string;
  beta_monthly_invoice_limit: string;
}

interface EditFormState {
  id: number;
  restaurant_name: string;
  owner_full_name: string;
  owner_email: string;
  subscription_plan: string;
  status: string;
  beta_days: string;
  beta_monthly_invoice_limit: string;
}

interface OneTimeCredentials {
  restaurantName: string;
  email: string;
  password: string;
  appUrl: string;
  betaDays: number;
  ocrLimit: number;
}

const INITIAL_ADD_FORM: AddFormState = {
  restaurant_name: '',
  contact_name: '',
  email: '',
  tax_id: '',
  phone: '',
  subscription_status: 'BETA_FOUNDER',
  beta_days: '60',
  beta_monthly_invoice_limit: '150',
};

function resolvePlanKey(user: AdminRestaurantItem): 'SANDBOX' | 'PRO' | 'OPERACIONES' {
  if (user.status === 'BETA_FOUNDER' || user.subscription_status === 'BETA_FOUNDER') {
    return 'PRO';
  }
  const raw = (user.subscription_plan || user.plan_name || user.status || '').toUpperCase();
  if (raw.includes('OPERACIONES') || raw.includes('ENTERPRISE') || raw.includes('GRUPOS')) {
    return 'OPERACIONES';
  }
  if (raw.includes('PRO')) {
    return 'PRO';
  }
  return 'SANDBOX';
}

function getPlanBadgeMeta(user: AdminRestaurantItem): { label: string; className: string } {
  if (user.status === 'BETA_FOUNDER' || user.subscription_status === 'BETA_FOUNDER') {
    const days = user.beta_days_remaining;
    return {
      label: days !== null && days !== undefined ? `Beta Fundadores · ${days}d` : 'Beta Fundadores',
      className: 'bg-yellow-500/10 text-yellow-300 border-yellow-500/30',
    };
  }
  const planKey = resolvePlanKey(user);
  if (planKey === 'OPERACIONES') {
    return {
      label: 'Operaciones / Grupos',
      className: 'bg-purple-500/10 text-purple-400 border-purple-500/20',
    };
  }
  if (planKey === 'PRO') {
    return {
      label: 'CFO PRO (149€)',
      className: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
    };
  }
  return {
    label: 'Sandbox (0€)',
    className: 'bg-gray-800 text-gray-400 border-gray-700',
  };
}

function getErrorMessage(error: unknown, fallback: string): string {
  if (error && typeof error === 'object' && 'response' in error) {
    const res = (error as { response?: { data?: Record<string, unknown> } }).response;
    const data = res?.data;
    if (data) {
      if (typeof data.error === 'string' && data.error) return data.error;
      if (typeof data.detail === 'string' && data.detail) return data.detail;
      for (const val of Object.values(data)) {
        if (Array.isArray(val) && typeof val[0] === 'string') return val[0];
        if (typeof val === 'string' && val) return val;
      }
    }
  }
  return fallback;
}

function formatDateShort(iso?: string | null): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '—';
  return parsed.toLocaleDateString('es-ES', { day: '2-digit', month: 'short' });
}

export default function ManageLeadsPage() {
  const [searchTerm, setSearchTerm] = useState('');
  const [recentUsers, setRecentUsers] = useState<AdminRestaurantItem[]>([]);
  const [showAddModal, setShowAddModal] = useState(false);
  const [addForm, setAddForm] = useState<AddFormState>(INITIAL_ADD_FORM);
  const [editingForm, setEditingForm] = useState<EditFormState | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [credentialsModal, setCredentialsModal] = useState<OneTimeCredentials | null>(null);

  const fetchData = useCallback(async () => {
    try {
      const usersRes = await apiClient.get<AdminRestaurantItem[]>('/admin/users/');
      if (Array.isArray(usersRes.data)) {
        setRecentUsers(usersRes.data);
      }
    } catch (err: unknown) {
      toast.error(getErrorMessage(err, 'Error al consultar la lista de restaurantes'));
    }
  }, []);

  const handleLogout = () => {
    sessionStorage.removeItem('admin_access_token');
    sessionStorage.removeItem('admin_refresh_token');
    sessionStorage.removeItem('admin_user');
    window.dispatchEvent(new CustomEvent('admin:unauthorized'));
  };

  useEffect(() => {
    let ignore = false;
    async function load() {
      try {
        const usersRes = await apiClient.get<AdminRestaurantItem[]>('/admin/users/');
        if (!ignore && Array.isArray(usersRes.data)) {
          setRecentUsers(usersRes.data);
        }
      } catch (err: unknown) {
        if (!ignore) {
          toast.error(getErrorMessage(err, 'Error al consultar la lista de restaurantes'));
        }
      }
    }
    void load();
    return () => {
      ignore = true;
    };
  }, []);

  const handleDeleteLead = async (user: AdminRestaurantItem) => {
    try {
      await apiClient.delete(`/admin/users/${user.id}/`);
      toast.success(`Local "${user.restaurant_name}" eliminado correctamente`);
      void fetchData();
    } catch (error: unknown) {
      toast.error(getErrorMessage(error, 'Error al eliminar el restaurante'));
    }
  };

  const handleQuickSuspendToggle = async (user: AdminRestaurantItem) => {
    const isCurrentlyBeta = user.status === 'BETA_FOUNDER';
    try {
      await apiClient.patch(`/admin/users/${user.id}/`, {
        status: isCurrentlyBeta ? 'EXPIRED' : 'BETA_FOUNDER',
        ...(isCurrentlyBeta ? {} : { beta_days: 60 }),
      });
      toast.success(
        isCurrentlyBeta
          ? `Acceso suspendido para "${user.restaurant_name}" (datos preservados)`
          : `Acceso Beta Fundador reactivado para "${user.restaurant_name}"`
      );
      void fetchData();
    } catch (error: unknown) {
      toast.error(getErrorMessage(error, 'No se pudo cambiar el estado del local'));
    }
  };

  const handleCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const payload: Record<string, unknown> = {
        name: addForm.restaurant_name.trim(),
        restaurant_name: addForm.restaurant_name.trim(),
        contact_name: addForm.contact_name.trim() || 'Propietario',
        email: addForm.email.trim().toLowerCase(),
        subscription_status: addForm.subscription_status,
      };
      if (addForm.tax_id.trim()) {
        payload.tax_id = addForm.tax_id.trim().toUpperCase();
      }
      if (addForm.phone.trim()) {
        payload.phone = addForm.phone.trim();
        payload.whatsapp = addForm.phone.trim();
      }
      if (addForm.subscription_status === 'BETA_FOUNDER') {
        payload.beta_days = Number(addForm.beta_days) || 60;
        payload.beta_monthly_invoice_limit = Number(addForm.beta_monthly_invoice_limit) || 150;
      } else if (addForm.subscription_status === 'ACTIVE') {
        payload.is_pro = true;
      }

      const res = await apiClient.post<AdminRestaurantItem>('/admin/users/', payload);
      const created = res.data;
      toast.success(`Local "${created.restaurant_name}" dado de alta`);
      setShowAddModal(false);
      setAddForm(INITIAL_ADD_FORM);

      if (created.temporary_password) {
        setCredentialsModal({
          restaurantName: created.restaurant_name,
          email: created.login_email || created.owner_email || String(payload.email),
          password: created.temporary_password,
          appUrl: created.app_url || 'https://app.simbionte.net',
          betaDays: created.beta_days_remaining ?? (Number(addForm.beta_days) || 60),
          ocrLimit: created.ocr_limit_month ?? (Number(addForm.beta_monthly_invoice_limit) || 150),
        });
      }
      void fetchData();
    } catch (error: unknown) {
      toast.error(getErrorMessage(error, 'Error al dar de alta el restaurante'));
    } finally {
      setSubmitting(false);
    }
  };

  const handleEditSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingForm) return;
    setSubmitting(true);
    try {
      const payload: Record<string, unknown> = {
        restaurant_name: editingForm.restaurant_name.trim(),
        subscription_plan: editingForm.subscription_plan,
        status: editingForm.status,
      };
      if (editingForm.status === 'BETA_FOUNDER') {
        if (editingForm.beta_days.trim()) {
          payload.beta_days = Number(editingForm.beta_days);
        }
        if (editingForm.beta_monthly_invoice_limit.trim()) {
          payload.beta_monthly_invoice_limit = Number(editingForm.beta_monthly_invoice_limit);
        }
      }
      await apiClient.patch(`/admin/users/${editingForm.id}/`, payload);
      toast.success(`Local "${editingForm.restaurant_name}" actualizado`);
      setEditingForm(null);
      void fetchData();
    } catch (error: unknown) {
      toast.error(getErrorMessage(error, 'Error al actualizar el restaurante'));
    } finally {
      setSubmitting(false);
    }
  };

  const copyToClipboard = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast.success(`${label} copiado al portapapeles`);
    } catch {
      toast.error('No se pudo acceder al portapapeles del navegador');
    }
  };

  const normalizedQuery = searchTerm.trim().toLowerCase();
  const filteredUsers = recentUsers.filter((user) => {
    if (!normalizedQuery) return true;
    return (
      (user.restaurant_name ?? '').toLowerCase().includes(normalizedQuery) ||
      (user.owner_full_name ?? '').toLowerCase().includes(normalizedQuery) ||
      (user.owner_email ?? '').toLowerCase().includes(normalizedQuery) ||
      (user.tax_id ?? '').toLowerCase().includes(normalizedQuery)
    );
  });

  const whatsAppOnboardingText = credentialsModal
    ? [
        `¡Hola! Ya tienes activo tu acceso al Programa Beta Fundadores (${credentialsModal.betaDays} días gratis, sin tarjeta) para *${credentialsModal.restaurantName}* en Simbionte:`,
        ``,
        `🌐 Acceso web / móvil: ${credentialsModal.appUrl}`,
        `📧 Email: ${credentialsModal.email}`,
        `🔑 Contraseña temporal: ${credentialsModal.password}`,
        `📄 Cupo mensual incluido: ${credentialsModal.ocrLimit} facturas/albaranes OCR`,
        ``,
        `Al entrar por primera vez solo tendrás que aceptar las condiciones Beta/RGPD y cambiar tu contraseña en Ajustes cuando quieras.`,
      ].join('\n')
    : '';

  return (
    <div className="min-h-screen bg-[#050505] text-white font-sans selection:bg-yellow-500/30">
      {/* --- TOP BAR --- */}
      <header className="border-b border-gray-800 bg-[#0a0a0a]/50 backdrop-blur-md sticky top-0 z-20">
        <div className="max-w-7xl mx-auto px-6 h-16 flex justify-between items-center">
          <div className="flex items-center gap-4">
            <Link href="/" className="text-gray-400 hover:text-white transition-colors">
              <ArrowLeft className="w-5 h-5" />
            </Link>
            <div className="bg-yellow-500/10 p-2 rounded-lg border border-yellow-500/20">
              <Activity className="w-5 h-5 text-yellow-500" />
            </div>
            <h1 className="text-lg font-bold tracking-tight text-gray-200">
              Cohorte Beta <span className="text-yellow-500">Fundadores</span>
            </h1>
          </div>

          <div className="flex items-center gap-4">
            <button
              type="button"
              onClick={handleLogout}
              className="flex items-center gap-2 text-gray-500 hover:text-red-500 transition-colors text-xs font-bold uppercase tracking-wider mr-2 cursor-pointer"
            >
              <LogOut className="w-4 h-4" /> Salir
            </button>
            <button
              type="button"
              onClick={() => {
                setAddForm(INITIAL_ADD_FORM);
                setShowAddModal(true);
              }}
              className="flex items-center gap-2 bg-yellow-500 hover:bg-yellow-600 text-black px-4 py-2 rounded-lg text-sm font-bold transition-all cursor-pointer"
            >
              <Plus className="w-4 h-4" /> Alta Beta Fundador
            </button>
            <div className="h-8 w-8 rounded-full bg-gradient-to-tr from-yellow-600 to-yellow-400 border-2 border-[#050505]" />
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-6 py-8 space-y-8">
        {/* --- TABLE --- */}
        <section className="rounded-xl bg-[#111] border border-gray-800 overflow-hidden">
          <div className="p-6 border-b border-gray-800 flex flex-col md:flex-row justify-between md:items-center gap-4">
            <div>
              <h2 className="text-lg font-bold text-gray-200">
                Administración de Locales y Cuotas ({recentUsers.length})
              </h2>
              <p className="text-sm text-gray-500">
                Control operativo de Beta Cerrada, consumo OCR/IA, errores y consentimiento RGPD
              </p>
            </div>

            <div className="relative">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-500" />
              <input
                type="text"
                placeholder="Buscar local, email o CIF..."
                className="pl-10 pr-4 py-2 bg-gray-900 border border-gray-700 rounded-lg text-sm text-white focus:outline-none focus:border-yellow-500 w-full md:w-72"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
              />
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm text-gray-400">
              <thead className="bg-gray-900/50 text-gray-200 uppercase tracking-wider text-xs">
                <tr>
                  <th className="px-5 py-4 font-bold">Restaurante / Titular</th>
                  <th className="px-5 py-4 font-bold">Modalidad / Estado</th>
                  <th className="px-5 py-4 font-bold">OCR Mes</th>
                  <th className="px-5 py-4 font-bold">Gasto IA</th>
                  <th className="px-5 py-4 font-bold">Legal RGPD</th>
                  <th className="px-5 py-4 font-bold">Actividad</th>
                  <th className="px-5 py-4 text-right font-bold">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-800">
                {filteredUsers.map((user) => {
                  const planBadge = getPlanBadgeMeta(user);
                  const ocrUsed = user.ocr_used_month ?? user.current_invoice_count ?? 0;
                  const ocrLimit = user.ocr_limit_month ?? 150;
                  const ocrPct = ocrLimit > 0 ? Math.min(100, Math.round((ocrUsed / ocrLimit) * 100)) : 0;
                  const errCount = user.ocr_errors_count ?? 0;
                  const aiCost = user.ai_cost_eur_month ?? 0;

                  return (
                    <tr key={user.id} className="hover:bg-gray-800/30 transition-colors">
                      <td className="px-5 py-4">
                        <div className="font-bold text-white flex items-center gap-2">
                          <span>{user.restaurant_name}</span>
                          {user.tax_id && (
                            <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-gray-800 text-gray-300 border border-gray-700">
                              {user.tax_id}
                            </span>
                          )}
                        </div>
                        <div className="text-xs text-gray-500 mt-1">
                          {user.owner_full_name || '—'} · {user.owner_email || '—'} ·{' '}
                          {user.owner_phone || 'Sin teléfono'}
                        </div>
                      </td>

                      <td className="px-5 py-4 space-y-1.5">
                        <span
                          className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium border ${planBadge.className}`}
                        >
                          {planBadge.label}
                        </span>
                        <div className="flex items-center gap-1.5 text-xs">
                          {user.status === 'ACTIVE' && <CheckCircle className="w-3.5 h-3.5 text-green-500" />}
                          {user.status === 'BETA_FOUNDER' && (
                            <Sparkles className="w-3.5 h-3.5 text-yellow-400" />
                          )}
                          {user.status === 'TRIAL' && <Activity className="w-3.5 h-3.5 text-amber-400" />}
                          {(user.status === 'CANCELED' || user.status === 'EXPIRED') && (
                            <XCircle className="w-3.5 h-3.5 text-red-500" />
                          )}
                          <span
                            className={
                              user.status === 'ACTIVE'
                                ? 'text-green-400 font-medium'
                                : user.status === 'BETA_FOUNDER'
                                  ? 'text-yellow-300 font-medium'
                                  : user.status === 'TRIAL'
                                    ? 'text-amber-300 font-medium'
                                    : 'text-red-400 font-medium'
                            }
                          >
                            {user.status}
                          </span>
                        </div>
                      </td>

                      <td className="px-5 py-4">
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-xs text-white font-semibold">
                            {ocrUsed} / {ocrLimit}
                          </span>
                          {errCount > 0 && (
                            <span
                              title={`${errCount} error(es) OCR en los últimos 30 días`}
                              className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-red-500/15 border border-red-500/30 text-red-300 text-[10px] font-semibold"
                            >
                              <AlertTriangle className="w-3 h-3" /> {errCount} err
                            </span>
                          )}
                        </div>
                        <div className="w-28 h-1.5 bg-gray-800 rounded-full overflow-hidden mt-1.5">
                          <div
                            className={`h-full rounded-full ${
                              ocrPct >= 90
                                ? 'bg-red-500'
                                : ocrPct >= 75
                                  ? 'bg-amber-400'
                                  : 'bg-emerald-400'
                            }`}
                            style={{ width: `${ocrPct}%` }}
                          />
                        </div>
                      </td>

                      <td className="px-5 py-4 font-mono text-xs text-gray-200">
                        {aiCost.toFixed(2)} €
                      </td>

                      <td className="px-5 py-4">
                        {user.legal_accepted ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-xs font-medium bg-emerald-500/10 text-emerald-300 border border-emerald-500/30">
                            <ShieldCheck className="w-3.5 h-3.5" /> Aceptado
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-xs font-medium bg-amber-500/10 text-amber-300 border border-amber-500/30">
                            <ShieldAlert className="w-3.5 h-3.5" /> Pendiente
                          </span>
                        )}
                      </td>

                      <td className="px-5 py-4 font-mono text-xs">
                        <div>Últ. doc: {formatDateShort(user.last_invoice_at)}</div>
                        <div className="text-[11px] text-gray-600">
                          Alta: {formatDateShort(user.created_at)}
                        </div>
                      </td>

                      <td className="px-5 py-4 text-right">
                        <div className="flex justify-end gap-1.5">
                          {(user.status === 'BETA_FOUNDER' || user.status === 'EXPIRED') && (
                            <button
                              type="button"
                              title={
                                user.status === 'BETA_FOUNDER'
                                  ? 'Suspender acceso (preserva datos)'
                                  : 'Reactivar Beta Fundador 60d'
                              }
                              onClick={() => void handleQuickSuspendToggle(user)}
                              className={`p-2 rounded transition-colors cursor-pointer ${
                                user.status === 'BETA_FOUNDER'
                                  ? 'hover:bg-amber-500/20 text-gray-400 hover:text-amber-300'
                                  : 'hover:bg-emerald-500/20 text-gray-400 hover:text-emerald-300'
                              }`}
                            >
                              <Power className="w-4 h-4" />
                            </button>
                          )}
                          <button
                            type="button"
                            title="Editar cupo, días o estado"
                            onClick={() =>
                              setEditingForm({
                                id: user.id,
                                restaurant_name: user.restaurant_name,
                                owner_full_name: user.owner_full_name || '—',
                                owner_email: user.owner_email || '—',
                                subscription_plan: resolvePlanKey(user),
                                status: user.status || 'BETA_FOUNDER',
                                beta_days:
                                  user.beta_days_remaining !== null &&
                                  user.beta_days_remaining !== undefined
                                    ? String(user.beta_days_remaining)
                                    : '60',
                                beta_monthly_invoice_limit: String(
                                  user.beta_monthly_invoice_limit ?? user.ocr_limit_month ?? 150
                                ),
                              })
                            }
                            className="p-2 hover:bg-gray-700 rounded text-gray-400 hover:text-white transition-colors cursor-pointer"
                          >
                            <Edit2 className="w-4 h-4" />
                          </button>
                          <button
                            type="button"
                            title="Eliminar restaurante"
                            onClick={() => void handleDeleteLead(user)}
                            className="p-2 hover:bg-red-500/20 rounded text-gray-400 hover:text-red-500 transition-colors cursor-pointer"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      </main>

      {/* --- MODAL ALTA ASISTIDA BETA FUNDADOR --- */}
      {showAddModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm p-4">
          <div className="bg-[#111] border border-gray-800 rounded-2xl w-full max-w-lg overflow-hidden shadow-2xl">
            <div className="p-6 border-b border-gray-800 flex justify-between items-center">
              <div>
                <h3 className="text-xl font-bold text-yellow-400">Alta Asistida · Beta Fundador</h3>
                <p className="text-xs text-gray-500 mt-0.5">
                  Sin tarjeta ni Lemon Squeezy. Contraseña temporal generada una sola vez.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowAddModal(false)}
                className="text-gray-500 hover:text-white cursor-pointer"
              >
                <X />
              </button>
            </div>
            <form onSubmit={(e) => void handleCreateSubmit(e)} className="p-6 space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-bold text-gray-400 uppercase mb-1">
                    Restaurante *
                  </label>
                  <input
                    required
                    value={addForm.restaurant_name}
                    onChange={(e) => setAddForm({ ...addForm, restaurant_name: e.target.value })}
                    placeholder="Ej. Taberna La Carmela"
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-sm focus:border-yellow-500 outline-none text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-gray-400 uppercase mb-1">
                    Nombre Contacto
                  </label>
                  <input
                    value={addForm.contact_name}
                    onChange={(e) => setAddForm({ ...addForm, contact_name: e.target.value })}
                    placeholder="Ej. Carlos Ruiz"
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-sm focus:border-yellow-500 outline-none text-white"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-bold text-gray-400 uppercase mb-1">
                    Email Acceso *
                  </label>
                  <input
                    required
                    type="email"
                    value={addForm.email}
                    onChange={(e) => setAddForm({ ...addForm, email: e.target.value })}
                    placeholder="gerencia@restaurante.es"
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-sm focus:border-yellow-500 outline-none text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-gray-400 uppercase mb-1">
                    CIF / NIF <span className="text-gray-600 font-normal">(Opcional)</span>
                  </label>
                  <input
                    value={addForm.tax_id}
                    onChange={(e) => setAddForm({ ...addForm, tax_id: e.target.value })}
                    placeholder="B12345674"
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-sm uppercase focus:border-yellow-500 outline-none text-white"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-bold text-gray-400 uppercase mb-1">
                    WhatsApp E.164 <span className="text-gray-600 font-normal">(Opcional)</span>
                  </label>
                  <input
                    type="tel"
                    value={addForm.phone}
                    onChange={(e) => setAddForm({ ...addForm, phone: e.target.value })}
                    placeholder="+34600112233"
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-sm focus:border-yellow-500 outline-none text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-gray-400 uppercase mb-1">
                    Modalidad
                  </label>
                  <select
                    value={addForm.subscription_status}
                    onChange={(e) =>
                      setAddForm({
                        ...addForm,
                        subscription_status: e.target.value as AddFormState['subscription_status'],
                      })
                    }
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-sm focus:border-yellow-500 outline-none text-white"
                  >
                    <option value="BETA_FOUNDER">Beta Fundadores (60 días · Sin tarjeta)</option>
                    <option value="TRIAL">Trial estándar (7 días)</option>
                    <option value="ACTIVE">PRO Activo</option>
                    <option value="FREE">Sandbox</option>
                  </select>
                </div>
              </div>

              {addForm.subscription_status === 'BETA_FOUNDER' && (
                <div className="grid grid-cols-2 gap-4 p-3 rounded-xl bg-yellow-500/5 border border-yellow-500/20">
                  <div>
                    <label className="block text-xs font-bold text-yellow-300 uppercase mb-1">
                      Duración (días)
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={365}
                      value={addForm.beta_days}
                      onChange={(e) => setAddForm({ ...addForm, beta_days: e.target.value })}
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-sm focus:border-yellow-500 outline-none text-white"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-yellow-300 uppercase mb-1">
                      Cupo OCR / mes
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={2000}
                      value={addForm.beta_monthly_invoice_limit}
                      onChange={(e) =>
                        setAddForm({ ...addForm, beta_monthly_invoice_limit: e.target.value })
                      }
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-sm focus:border-yellow-500 outline-none text-white"
                    />
                  </div>
                </div>
              )}

              <button
                type="submit"
                disabled={submitting}
                className="w-full bg-yellow-500 hover:bg-yellow-600 text-black font-bold py-3 rounded-xl transition-all mt-2 disabled:opacity-50 cursor-pointer"
              >
                {submitting ? 'Generando acceso...' : 'Dar de Alta y Generar Credenciales'}
              </button>
            </form>
          </div>
        </div>
      )}

      {/* --- MODAL EDICIÓN OPERATIVA --- */}
      {editingForm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm p-4">
          <div className="bg-[#111] border border-gray-800 rounded-2xl w-full max-w-md overflow-hidden shadow-2xl">
            <div className="p-6 border-b border-gray-800 flex justify-between items-center">
              <h3 className="text-xl font-bold text-yellow-400">Gestionar Local</h3>
              <button
                type="button"
                onClick={() => setEditingForm(null)}
                className="text-gray-500 hover:text-white cursor-pointer"
              >
                <X />
              </button>
            </div>
            <form onSubmit={(e) => void handleEditSubmit(e)} className="p-6 space-y-4">
              <div>
                <label className="block text-xs font-bold text-gray-500 uppercase mb-1">
                  Nombre del Restaurante
                </label>
                <input
                  required
                  value={editingForm.restaurant_name}
                  onChange={(e) =>
                    setEditingForm({ ...editingForm, restaurant_name: e.target.value })
                  }
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-sm focus:border-yellow-500 outline-none text-white"
                />
              </div>

              <div className="text-xs text-gray-400 bg-gray-900/70 border border-gray-800 rounded-lg p-3 space-y-0.5">
                <div>
                  <span className="text-gray-500">Titular:</span> {editingForm.owner_full_name}
                </div>
                <div>
                  <span className="text-gray-500">Email:</span> {editingForm.owner_email}
                </div>
              </div>

              <div>
                <label className="block text-xs font-bold text-gray-500 uppercase mb-1">
                  Estado de Acceso
                </label>
                <select
                  value={editingForm.status}
                  onChange={(e) => setEditingForm({ ...editingForm, status: e.target.value })}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-sm focus:border-yellow-500 outline-none text-white"
                >
                  <option value="BETA_FOUNDER">Beta Fundadores (Activo)</option>
                  <option value="EXPIRED">Expirado / Suspendido (preserva datos)</option>
                  <option value="TRIAL">Trial (7 días)</option>
                  <option value="ACTIVE">Suscripción Activa (Pagando)</option>
                  <option value="CANCELED">Cancelado</option>
                  <option value="FREE">Sandbox</option>
                </select>
              </div>

              {editingForm.status === 'BETA_FOUNDER' && (
                <div className="grid grid-cols-2 gap-4 p-3 rounded-xl bg-yellow-500/5 border border-yellow-500/20">
                  <div>
                    <label className="block text-xs font-bold text-yellow-300 uppercase mb-1">
                      Fijar Días Restantes
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={365}
                      value={editingForm.beta_days}
                      onChange={(e) => setEditingForm({ ...editingForm, beta_days: e.target.value })}
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-sm focus:border-yellow-500 outline-none text-white"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-yellow-300 uppercase mb-1">
                      Cupo OCR / mes
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={2000}
                      value={editingForm.beta_monthly_invoice_limit}
                      onChange={(e) =>
                        setEditingForm({
                          ...editingForm,
                          beta_monthly_invoice_limit: e.target.value,
                        })
                      }
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-sm focus:border-yellow-500 outline-none text-white"
                    />
                  </div>
                </div>
              )}

              <button
                type="submit"
                disabled={submitting}
                className="w-full bg-yellow-500 hover:bg-yellow-600 text-black font-bold py-3 rounded-xl transition-all mt-2 disabled:opacity-50 cursor-pointer"
              >
                {submitting ? 'Guardando...' : 'Guardar Cambios'}
              </button>
            </form>
          </div>
        </div>
      )}

      {/* --- MODAL CREDENCIALES DE UN SOLO USO --- */}
      {credentialsModal && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/85 backdrop-blur-sm p-4">
          <div className="bg-[#0e1013] border border-emerald-500/40 rounded-2xl w-full max-w-lg overflow-hidden shadow-2xl p-6 space-y-5">
            <div className="flex items-start justify-between gap-4">
              <div>
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 text-xs font-semibold">
                  <CheckCircle className="w-3.5 h-3.5" /> Acceso Beta Fundador Activo
                </span>
                <h3 className="text-xl font-bold text-white mt-2">
                  Credenciales para {credentialsModal.restaurantName}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setCredentialsModal(null)}
                className="text-gray-500 hover:text-white cursor-pointer"
              >
                <X />
              </button>
            </div>

            <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs text-amber-200 leading-relaxed">
              <strong>Aviso de seguridad:</strong> esta contraseña temporal solo se muestra aquí una
              única vez y nunca se almacena en texto plano en la base de datos. Cópiala ahora para
              enviársela por WhatsApp.
            </div>

            <div className="space-y-3 bg-black/50 border border-gray-800 rounded-xl p-4 font-mono text-xs">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <div className="text-gray-500 uppercase text-[10px]">Email</div>
                  <div className="text-white text-sm select-all">{credentialsModal.email}</div>
                </div>
                <button
                  type="button"
                  onClick={() => void copyToClipboard(credentialsModal.email, 'Email')}
                  className="px-2.5 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-200 flex items-center gap-1 cursor-pointer"
                >
                  <Copy className="w-3.5 h-3.5" /> Copiar
                </button>
              </div>
              <div className="flex items-center justify-between gap-2 pt-2 border-t border-gray-800">
                <div>
                  <div className="text-gray-500 uppercase text-[10px]">Contraseña temporal</div>
                  <div className="text-emerald-300 text-base font-bold tracking-wider select-all">
                    {credentialsModal.password}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void copyToClipboard(credentialsModal.password, 'Contraseña')}
                  className="px-2.5 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-200 flex items-center gap-1 cursor-pointer"
                >
                  <Copy className="w-3.5 h-3.5" /> Copiar
                </button>
              </div>
            </div>

            <div className="flex flex-col sm:flex-row gap-3">
              <button
                type="button"
                onClick={() =>
                  void copyToClipboard(whatsAppOnboardingText, 'Mensaje para WhatsApp')
                }
                className="flex-1 bg-emerald-500 hover:bg-emerald-600 text-black font-bold py-3 px-4 rounded-xl text-sm flex items-center justify-center gap-2 transition-colors cursor-pointer"
              >
                <Copy className="w-4 h-4" /> Copiar mensaje para WhatsApp
              </button>
              <button
                type="button"
                onClick={() => setCredentialsModal(null)}
                className="px-5 py-3 rounded-xl bg-gray-800 hover:bg-gray-700 text-white text-sm font-semibold cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
