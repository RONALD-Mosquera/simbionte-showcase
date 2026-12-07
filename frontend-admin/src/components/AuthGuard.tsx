"use client";

import React, { useState, useEffect } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import { ShieldAlert, ArrowRight, Lock, Eye, EyeOff, Terminal, Activity, Mail, Loader2 } from 'lucide-react';
import axios from 'axios';
import { BASE_URL } from '@/lib/api';

interface AuthGuardProps {
  children: React.ReactNode;
}

interface GuardUser {
  role?: string;
  is_staff?: boolean;
  is_superuser?: boolean;
}

function isAdminSimbionteUser(user?: GuardUser | null): boolean {
  if (!user || user.role === 'SALES_REP') return false;
  return user.role === 'ADMIN_SIMBIONTE' || Boolean(user.is_staff) || Boolean(user.is_superuser);
}

function isSalesRepOnly(user?: GuardUser | null): boolean {
  return Boolean(user && user.role === 'SALES_REP' && !isAdminSimbionteUser(user));
}

function isSalesRepPath(pathname?: string | null): boolean {
  if (!pathname) return false;
  return pathname === '/sales-rep' || pathname.startsWith('/sales-rep/');
}

export default function AuthGuard({ children }: AuthGuardProps) {
  const pathname = usePathname();
  const router = useRouter();
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [isRestrictedSalesRep, setIsRestrictedSalesRep] = useState(false);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [errorMessage, setErrorMessage] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [isSubmitting, setIsSubmitting] = useState(false);

  useEffect(() => {
    const token = sessionStorage.getItem('admin_access_token');
    const userStr = sessionStorage.getItem('admin_user');
    if (token && userStr) {
      try {
        const user = JSON.parse(userStr) as GuardUser;
        if (isAdminSimbionteUser(user)) {
          setIsAuthenticated(true);
          setIsRestrictedSalesRep(false);
        } else if (isSalesRepOnly(user)) {
          setIsAuthenticated(true);
          setIsRestrictedSalesRep(true);
        }
      } catch {
        sessionStorage.removeItem('admin_access_token');
        sessionStorage.removeItem('admin_user');
      }
    }
    setIsLoading(false);

    const handleUnauthorized = () => {
      setIsAuthenticated(false);
      setIsRestrictedSalesRep(false);
      sessionStorage.removeItem('admin_access_token');
      sessionStorage.removeItem('admin_refresh_token');
      sessionStorage.removeItem('admin_user');
      setErrorMessage('Sesión expirada. Por favor identifícate nuevamente.');
    };

    window.addEventListener('admin:unauthorized', handleUnauthorized);
    return () => {
      window.removeEventListener('admin:unauthorized', handleUnauthorized);
    };
  }, []);

  useEffect(() => {
    if (isAuthenticated && isRestrictedSalesRep && !isSalesRepPath(pathname)) {
      router.replace('/sales-rep');
    }
  }, [isAuthenticated, isRestrictedSalesRep, pathname, router]);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email || !password) {
      setErrorMessage('Ingresa email y contraseña.');
      return;
    }

    setIsSubmitting(true);
    setErrorMessage('');

    try {
      // 1. Obtener JWT
      const loginRes = await axios.post(`${BASE_URL}/api/v1/auth/login/`, {
        email: email.trim(),
        password,
      });

      const { access, refresh } = loginRes.data;

      // 2. Verificar datos y rol del usuario
      const meRes = await axios.get(`${BASE_URL}/api/v1/auth/me/`, {
        headers: { Authorization: `Bearer ${access}` },
      });

      const user = meRes.data as GuardUser;
      const adminActor = isAdminSimbionteUser(user);
      const salesRepActor = isSalesRepOnly(user);

      if (!adminActor && !salesRepActor) {
        setErrorMessage('Acceso Denegado: Esta terminal requiere rol ADMIN_SIMBIONTE o SALES_REP.');
        setIsSubmitting(false);
        return;
      }

      // 3. Persistir sesión segura
      sessionStorage.setItem('admin_access_token', access);
      if (refresh) sessionStorage.setItem('admin_refresh_token', refresh);
      sessionStorage.setItem('admin_user', JSON.stringify(user));

      setIsRestrictedSalesRep(salesRepActor);
      setIsAuthenticated(true);
      if (salesRepActor && !isSalesRepPath(pathname)) {
        router.replace('/sales-rep');
      }
    } catch (err: unknown) {
      let msg = 'Credenciales inválidas o servidor no disponible.';
      if (err && typeof err === 'object' && 'response' in err) {
        const response = (err as { response?: { data?: { detail?: string; error?: string } } }).response;
        msg = response?.data?.detail || response?.data?.error || msg;
      }
      setErrorMessage(msg);
    } finally {
      setIsSubmitting(false);
    }
  };

  if (isLoading) return null;

  if (!isAuthenticated) {
    return (
      <div className="fixed inset-0 z-[9999] flex items-center justify-center bg-[#050505] font-sans selection:bg-yellow-500/30 overflow-hidden">
        {/* --- DYNAMIC BACKGROUND SHAPES --- */}
        <div className="absolute top-[-10%] left-[-10%] w-[40%] h-[40%] bg-yellow-600/10 rounded-full blur-[120px] animate-pulse"></div>
        <div className="absolute bottom-[-10%] right-[-10%] w-[40%] h-[40%] bg-blue-600/5 rounded-full blur-[120px] animate-pulse" style={{ animationDelay: '1s' }}></div>

        {/* --- LOGIN CARD --- */}
        <div className="relative w-full max-w-md p-8 mx-4">
          <div className="absolute inset-0 bg-white/[0.02] border border-white/10 backdrop-blur-2xl rounded-3xl shadow-[0_0_50px_rgba(0,0,0,0.5)]"></div>
          
          <div className="relative space-y-8">
            {/* Header */}
            <div className="text-center space-y-3">
              <div className="inline-flex items-center justify-center p-3 bg-yellow-500/10 border border-yellow-500/20 rounded-2xl mb-2 group">
                <ShieldAlert className="w-8 h-8 text-yellow-500 group-hover:scale-110 transition-transform" />
              </div>
              <h1 className="text-3xl font-black tracking-tight text-white uppercase">
                Simbionte <span className="text-yellow-500">CEO</span>
              </h1>
              <p className="text-gray-400 text-sm font-medium">Terminal de Acceso Restringido • Zero-Trust Auth</p>
            </div>

            {/* Form */}
            <form onSubmit={handleLogin} className="space-y-4">
              <div className="space-y-1">
                <label className="text-[10px] font-bold text-gray-500 uppercase tracking-widest pl-1">Email Corporativo</label>
                <div className="relative group">
                  <Mail className="absolute left-4 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-500 pointer-events-none" />
                  <input
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="admin@simbionte.net"
                    className="w-full bg-gray-900/50 border border-white/10 group-hover:border-yellow-500/30 backdrop-blur-md rounded-xl py-3.5 pl-12 pr-4 text-sm text-white focus:outline-none focus:border-yellow-500 transition-all placeholder:text-gray-700"
                    autoFocus
                    required
                  />
                </div>
              </div>

              <div className="space-y-1">
                <label className="text-[10px] font-bold text-gray-500 uppercase tracking-widest pl-1">Clave Criptográfica</label>
                <div className="relative group">
                  <Lock className="absolute left-4 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-500 pointer-events-none" />
                  <input
                    type={showPassword ? "text" : "password"}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••••••••••"
                    className="w-full bg-gray-900/50 border border-white/10 group-hover:border-yellow-500/30 backdrop-blur-md rounded-xl py-3.5 pl-12 pr-12 text-sm text-white focus:outline-none focus:border-yellow-500 transition-all placeholder:text-gray-700"
                    required
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    className="absolute right-4 top-1/2 -translate-y-1/2 text-gray-500 hover:text-white transition-colors"
                  >
                    {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
              </div>

              {errorMessage && (
                <p className="text-red-400 text-xs font-semibold text-center pt-1 animate-pulse">
                  {errorMessage}
                </p>
              )}

              <button
                type="submit"
                disabled={isSubmitting}
                className="group relative w-full bg-yellow-500 hover:bg-yellow-400 disabled:opacity-50 text-black font-black py-4 rounded-xl transition-all shadow-[0_10px_30px_rgba(234,179,8,0.1)] overflow-hidden mt-2"
              >
                <span className="relative z-10 flex items-center justify-center gap-2">
                  {isSubmitting ? (
                    <>
                      <Loader2 className="w-4 h-4 animate-spin" /> VALIDANDO SESIÓN...
                    </>
                  ) : (
                    <>
                      INICIAR SISTEMA <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition-transform" />
                    </>
                  )}
                </span>
                <div className="absolute inset-0 bg-white/20 translate-y-full group-hover:translate-y-0 transition-transform duration-300"></div>
              </button>
            </form>

            {/* Footer */}
            <div className="flex justify-between items-center text-[9px] font-bold text-gray-600 uppercase tracking-widest border-t border-white/5 pt-6">
              <div className="flex items-center gap-2">
                <Terminal className="w-3 h-3" /> JWT Bearer Auth
              </div>
              <div className="flex items-center gap-2">
                <Activity className="w-3 h-3 text-green-500 animate-pulse" /> Uplink Active
              </div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (isRestrictedSalesRep && !isSalesRepPath(pathname)) {
    return (
      <div className="min-h-screen bg-[#050505] text-gray-400 flex items-center justify-center text-xs font-mono uppercase tracking-widest">
        Redirigiendo al portal comercial...
      </div>
    );
  }

  return <>{children}</>;
}
