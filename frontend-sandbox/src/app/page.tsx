"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import { Menu, X, ArrowRight, AlertTriangle, TrendingUp, Shield, MessageSquare, Check, Lock, Building2, Clock } from "lucide-react";
import Link from "next/link";
import { SimbionteLogo } from "@/components/SimbionteLogo";

const SALES_REP_STORAGE_KEY = "simbionte_sales_rep_code";
const SALES_REP_EVENT = "simbionte:sales-rep-updated";
const SALES_REP_CODE_RE = /^[A-Za-z0-9_-]{1,64}$/;

function subscribeSalesRep(callback: () => void): () => void {
  if (typeof window === "undefined") return () => {};
  window.addEventListener(SALES_REP_EVENT, callback);
  window.addEventListener("storage", callback);
  return () => {
    window.removeEventListener(SALES_REP_EVENT, callback);
    window.removeEventListener("storage", callback);
  };
}

function getSalesRepSnapshot(): string | null {
  if (typeof window === "undefined") return null;
  try {
    const params = new URLSearchParams(window.location.search);
    const fromUrl = params.get("rep")?.trim() || "";
    if (SALES_REP_CODE_RE.test(fromUrl)) {
      return fromUrl;
    }
    const stored = window.sessionStorage.getItem(SALES_REP_STORAGE_KEY)?.trim() || "";
    if (SALES_REP_CODE_RE.test(stored)) {
      return stored;
    }
  } catch {
    return null;
  }
  return null;
}

export default function Home() {
  const [billingCycle, setBillingCycle] = useState<'monthly' | 'semiannual' | 'annual'>('annual');
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const salesRepCode = useSyncExternalStore(subscribeSalesRep, getSalesRepSnapshot, () => null);

  useEffect(() => {
    try {
      const params = new URLSearchParams(window.location.search);
      const fromUrl = params.get("rep")?.trim() || "";
      if (SALES_REP_CODE_RE.test(fromUrl)) {
        window.sessionStorage.setItem(SALES_REP_STORAGE_KEY, fromUrl);
        window.dispatchEvent(new Event(SALES_REP_EVENT));
      }
    } catch {
      // Ignorar errores de sessionStorage
    }
  }, []);

  const getPrice = () => {
    switch (billingCycle) {
      case 'monthly': return '149';
      case 'semiannual': return '129';
      case 'annual': return '119';
    }
  };

  const getOperationsPrice = () => {
    switch (billingCycle) {
      case 'monthly': return '249';
      case 'semiannual': return '219';
      case 'annual': return '199';
    }
  };

  const appRegisterUrl = salesRepCode
    ? `https://app.simbionte.net/register?rep=${encodeURIComponent(salesRepCode)}`
    : "https://app.simbionte.net/register";

  const demoHref = salesRepCode
    ? `/demo?rep=${encodeURIComponent(salesRepCode)}`
    : "/demo";

  return (
    <div className="dark bg-[#0f0f11] font-[var(--font-display)] text-slate-100 selection:bg-[#ccff00] selection:text-black min-h-screen">
      <div className="noise-overlay pointer-events-none"></div>
      
      {/* Navigation */}
      <nav className="relative border-b border-[#ccff00]/40 bg-[#0f0f11]/80 backdrop-blur-md sticky top-0 z-40">
        <div className="flex items-center justify-between p-6">
          <div className="flex items-center gap-2">
            <SimbionteLogo showText={false} className="w-8 h-8 rounded-md" />
            <h2 className="text-[#ccff00] text-xl font-bold tracking-tighter font-[var(--font-mono)] uppercase">
              Simbionte
            </h2>
          </div>
          <div className="flex items-center gap-4">
            <Link
              href={demoHref}
              className="hidden md:inline-block text-xs font-[var(--font-mono)] text-[#ccff00] hover:text-white uppercase tracking-widest transition-colors"
            >
              Simulador
            </Link>
            <a
              href="#pricing"
              className="hidden md:inline-block text-xs font-[var(--font-mono)] text-slate-300 hover:text-[#ccff00] uppercase tracking-widest transition-colors"
            >
              Precios
            </a>
            <Link
              href={demoHref}
              className="hidden md:inline-block text-xs font-[var(--font-mono)] text-[#ccff00] hover:text-white uppercase tracking-widest transition-colors"
            >
              Iniciar Sesión
            </Link>
            <button
              type="button"
              aria-label={mobileMenuOpen ? "Cerrar menú" : "Abrir menú"}
              aria-expanded={mobileMenuOpen}
              onClick={() => setMobileMenuOpen((prev) => !prev)}
              className="md:hidden p-2 border border-[#ccff00]/40 hover:bg-[#ccff00]/10 transition-colors"
            >
              {mobileMenuOpen ? (
                <X className="text-[#ccff00]" size={24} />
              ) : (
                <Menu className="text-[#ccff00]" size={24} />
              )}
            </button>
          </div>
        </div>

        {mobileMenuOpen && (
          <div className="md:hidden border-t border-[#ccff00]/30 bg-[#0f0f11] px-6 py-4 flex flex-col gap-3 font-[var(--font-mono)] text-sm uppercase tracking-wider">
            <Link
              href={demoHref}
              onClick={() => setMobileMenuOpen(false)}
              className="py-2 text-[#ccff00] hover:text-white transition-colors"
            >
              Simulador
            </Link>
            <a
              href="#pricing"
              onClick={() => setMobileMenuOpen(false)}
              className="py-2 text-slate-300 hover:text-[#ccff00] transition-colors"
            >
              Precios
            </a>
            <Link
              href={demoHref}
              onClick={() => setMobileMenuOpen(false)}
              className="py-2 text-white hover:text-[#ccff00] transition-colors border-t border-white/10 pt-3"
            >
              Iniciar Sesión
            </Link>
          </div>
        )}
      </nav>

      <main className="relative overflow-x-hidden">
        {/* Hero Section */}
        <section className="px-6 pt-16 pb-12 flex flex-col gap-10 max-w-4xl mx-auto">
          <div className="relative">
            {/* Industrial Decoration */}
            <div className="absolute -top-6 -left-2 text-xs font-[var(--font-mono)] text-[#ccff00]/40 uppercase tracking-widest">
              System_Protocol_v4.0.1
            </div>
            
            <h1 className="text-5xl md:text-7xl font-black leading-[0.9] tracking-tighter uppercase mb-8 break-words text-white">
              Tu restaurante <span className="text-[#ccff00] italic">te roba</span> dinero todos los días.
            </h1>
            
            <div className="border-l-4 border-[#ccff00] pl-6 py-4 bg-[#ccff00]/5">
              <p className="font-[var(--font-mono)] text-base md:text-lg leading-relaxed text-slate-300">
                Simbionte es el primer CFO Virtual que no te da gráficos inútiles, te da <span className="bg-[#ccff00] text-black px-1 font-bold">ÓRDENES directas</span> para salvar tu margen y evitar multas de Hacienda. Entra al simulador sin tarjeta de crédito.
              </p>
            </div>
          </div>

          {/* CTA Area */}
          <div className="flex flex-col gap-4 max-w-xl">
            <Link 
              href={demoHref}
              className="group relative w-full bg-[#ccff00] py-6 px-8 flex items-center justify-between overflow-hidden transition-transform active:scale-95 hover:bg-[#bbe600]"
            >
              <span className="text-black font-black text-xl uppercase tracking-tight">
                🟢 Entrar al Simulador Interactivo
              </span>
              <ArrowRight className="text-black group-hover:translate-x-2 transition-transform" size={28} />
            </Link>

            {/* Scarcity Terminal Box */}
            <div className="border border-[#ccff00]/40 bg-black/60 p-5 font-[var(--font-mono)]">
              <div className="flex items-center gap-2 text-[#ccff00] text-sm mb-3 animate-pulse">
                <AlertTriangle size={18} />
                <span className="uppercase tracking-widest font-bold">ALERTA DE ACCESO CRÍTICO</span>
              </div>
              <p className="text-xs text-slate-300 mb-4">
                🔥 Acceso Beta estrictamente limitado a 50 restaurantes este mes para garantizar el aprendizaje de la IA. Quedan 3 plazas disponibles para conectar datos reales.
              </p>
              <div className="h-4 w-full bg-[#ccff00]/10 border border-[#ccff00]/20 overflow-hidden relative">
                <div className="h-full bg-[#ccff00] transition-all duration-1000 ease-out" style={{ width: "94%" }}></div>
              </div>
              <div className="flex justify-between mt-2 text-xs text-[#ccff00]/60 font-bold">
                <span>47/50 ASIGNADOS</span>
                <span>94% CAPACIDAD</span>
              </div>
            </div>
          </div>
        </section>

        {/* Stats Grid (Industrial) */}
        <section className="px-6 py-16 grid grid-cols-1 md:grid-cols-2 gap-6 border-t border-[#ccff00]/20 max-w-4xl mx-auto">
          <div className="md:col-span-2 mb-2">
            <h3 className="font-[var(--font-mono)] text-sm text-[#ccff00] uppercase tracking-[0.3em]">
              Estado del Sistema: Activo
            </h3>
          </div>
          <div className="border border-[#ccff00]/30 p-6 bg-[#1a1a1c]/50">
            <p className="text-xs font-[var(--font-mono)] text-[#ccff00]/60 uppercase mb-2">Margen Recuperado</p>
            <p className="text-4xl font-bold text-white mb-3">+22%</p>
            <div className="flex items-center gap-2 text-xs text-[#ccff00] font-[var(--font-mono)]">
              <TrendingUp size={16} />
              <span>OPTIMIZADO</span>
            </div>
          </div>
          <div className="border border-[#ccff00]/30 p-6 bg-[#1a1a1c]/50">
            <p className="text-xs font-[var(--font-mono)] text-[#ccff00]/60 uppercase mb-2">Riesgo Hacienda</p>
            <p className="text-4xl font-bold text-white mb-3">0.00</p>
            <div className="flex items-center gap-2 text-xs text-[#ccff00] font-[var(--font-mono)]">
              <Shield size={16} />
              <span>PROTEGIDO</span>
            </div>
          </div>
          <div className="md:col-span-2 border border-[#ccff00]/30 p-6 bg-[#ccff00]/5 flex items-center justify-between">
            <div>
              <p className="text-xs font-[var(--font-mono)] text-[#ccff00]/60 uppercase mb-1">Auditorías IA</p>
              <p className="text-2xl font-bold text-white uppercase">Vigilancia 24/7</p>
            </div>
            <div className="flex gap-2">
              <span className="w-3 h-3 bg-[#ccff00] rounded-full animate-pulse"></span>
              <span className="w-3 h-3 bg-[#ccff00]/40 rounded-full"></span>
              <span className="w-3 h-3 bg-[#ccff00]/40 rounded-full"></span>
            </div>
          </div>
        </section>

        {/* Pricing Section */}
        <section id="pricing" className="px-6 py-20 border-t border-[#ccff00]/20 max-w-5xl mx-auto flex flex-col items-center">
          <div className="text-center mb-10">
            <h2 className="text-3xl md:text-5xl font-black uppercase text-white mb-4 tracking-tighter">
              Plan <span className="text-[#ccff00]">CFO PRO</span>
            </h2>
            <p className="text-slate-400 font-[var(--font-mono)] text-sm max-w-xl mx-auto">
              Precios netos B2B (+ IVA). Desbloquea el terminal completo del CFO Virtual para 1 CIF (1 Local) y hasta 500 documentos OCR/mes.
            </p>
          </div>

          {/* Pricing Selector Grid */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-10 w-full max-w-2xl font-[var(--font-mono)]">
            <button
              type="button"
              onClick={() => setBillingCycle('monthly')}
              className={`p-4 border text-left transition-all relative ${billingCycle === 'monthly' ? 'border-[#ccff00] bg-[#ccff00]/5 shadow-[0_0_15px_rgba(204,255,0,0.15)]' : 'border-slate-800 bg-black/40 hover:border-slate-700'}`}
            >
              <div className="text-sm uppercase font-bold text-white mb-1">Mensual</div>
              <div className="text-xs text-slate-400">149 € / mes + IVA</div>
              <div className="absolute top-4 right-4 w-4 h-4 rounded-full border border-slate-600 flex items-center justify-center">
                {billingCycle === 'monthly' && <div className="w-2 h-2 bg-[#ccff00] rounded-full" />}
              </div>
            </button>
            <button
              type="button"
              onClick={() => setBillingCycle('semiannual')}
              className={`p-4 border text-left transition-all relative ${billingCycle === 'semiannual' ? 'border-[#ccff00] bg-[#ccff00]/5 shadow-[0_0_15px_rgba(204,255,0,0.15)]' : 'border-slate-800 bg-black/40 hover:border-slate-700'}`}
            >
              <div className="text-sm uppercase font-bold text-white mb-1">Semestral</div>
              <div className="text-xs text-slate-400">774 € + IVA cada 6 meses</div>
              <div className="absolute top-4 right-4 w-4 h-4 rounded-full border border-slate-600 flex items-center justify-center">
                {billingCycle === 'semiannual' && <div className="w-2 h-2 bg-[#ccff00] rounded-full" />}
              </div>
            </button>
            <button
              type="button"
              onClick={() => setBillingCycle('annual')}
              className={`p-4 border text-left transition-all relative ${billingCycle === 'annual' ? 'border-[#ccff00] bg-[#ccff00]/5 shadow-[0_0_15px_rgba(204,255,0,0.15)]' : 'border-slate-800 bg-black/40 hover:border-slate-700'}`}
            >
              <div className="absolute -top-3 left-1/2 -translate-x-1/2 bg-[#ccff00] text-black text-[10px] uppercase font-black px-3 py-1 rounded shadow-[0_0_10px_rgba(204,255,0,0.5)] whitespace-nowrap tracking-wider">
                Ahorro 20%
              </div>
              <div className="text-sm uppercase font-bold text-white mb-1">Anual</div>
              <div className="text-xs text-slate-400">1.428 € + IVA al año</div>
              <div className="absolute top-4 right-4 w-4 h-4 rounded-full border border-slate-600 flex items-center justify-center">
                {billingCycle === 'annual' && <div className="w-2 h-2 bg-[#ccff00] rounded-full" />}
              </div>
            </button>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-5 gap-6 w-full items-stretch">
            {/* Pricing Card: CFO PRO */}
            <div className="lg:col-span-3 bg-[#0f0f11] border border-[#ccff00] relative group flex flex-col justify-between">
              <div className="absolute inset-0 bg-[#ccff00]/5 group-hover:bg-[#ccff00]/10 transition-colors pointer-events-none"></div>

              <div className="p-8 border-b border-[#ccff00]/20 relative">
                <h3 className="font-[var(--font-mono)] text-[#ccff00] text-xl font-bold uppercase tracking-widest mb-4 flex items-center gap-2">
                  <SimbionteLogo showText={false} className="w-6 h-6 rounded-sm" /> CFO PRO
                </h3>
                <div className="flex items-baseline gap-2 mb-2">
                  <span className="text-5xl font-black text-white">{getPrice()} €</span>
                  <span className="text-slate-400 font-[var(--font-mono)]">/ mes + IVA</span>
                </div>
                <p className="text-[#ccff00] text-xs sm:text-sm font-[var(--font-mono)]">
                  {billingCycle === 'annual' && '1.428 € + IVA al año (Facturado anualmente · Ahorro 20%)'}
                  {billingCycle === 'semiannual' && '774 € + IVA cada 6 meses (Facturado semestralmente)'}
                  {billingCycle === 'monthly' && '149 € + IVA / mes (Renovación mensual)'}
                </p>
              </div>

              <div className="p-8 pb-6 space-y-4 font-[var(--font-mono)] text-slate-300 text-sm">
                <div className="flex items-start gap-3">
                  <Check className="text-[#ccff00] shrink-0" size={18} />
                  <span>1 CIF (1 Local) y 1 WhatsApp operativo</span>
                </div>
                <div className="flex items-start gap-3">
                  <Check className="text-[#ccff00] shrink-0" size={18} />
                  <span>Hasta 500 documentos OCR/mes (facturas y albaranes)</span>
                </div>
                <div className="flex items-start gap-3">
                  <Check className="text-[#ccff00] shrink-0" size={18} />
                  <span>Escudo preventivo Anti-HERMES + Open Banking PSD2 (Plaid)</span>
                </div>
                <div className="flex items-start gap-3">
                  <Check className="text-[#ccff00] shrink-0" size={18} />
                  <span>CFO Virtual 24/7 con órdenes prescriptivas directas</span>
                </div>
              </div>

              <div className="px-8 pb-8 flex flex-col gap-3 items-center relative">
                <a
                  href={appRegisterUrl}
                  className="w-full bg-[#ccff00] text-black font-black uppercase py-4 hover:bg-[#bbe600] active:scale-[0.98] transition-all flex justify-center items-center gap-2"
                >
                  Activar CFO PRO Ahora
                  <Lock size={18} />
                </a>
                <Link
                  href={demoHref}
                  className="w-full border border-[#ccff00]/40 text-[#ccff00] font-[var(--font-mono)] text-xs uppercase py-3 hover:bg-[#ccff00]/10 transition-all flex justify-center items-center gap-2"
                >
                  Probar Simulador Interactivo
                  <ArrowRight size={15} />
                </Link>

                <p className="mt-2 text-[10px] text-slate-500 font-[var(--font-mono)] text-center leading-relaxed">
                  Uso justo: Incluye 1 CIF (1 Local) y hasta 500 documentos OCR/mes (facturas y albaranes). Garantía de Activación B2B de 14 días.
                </p>
              </div>
            </div>

            {/* Disabled Anchor Card: OPERACIONES / GRUPOS */}
            <div className="lg:col-span-2 bg-[#0b0b0d] border border-[#7C3AED]/30 p-7 flex flex-col justify-between opacity-85">
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-1 bg-[#7C3AED]/15 border border-[#7C3AED]/30 text-[#7C3AED] text-[10px] font-[var(--font-mono)] uppercase tracking-widest font-bold">
                    <Clock size={12} /> Próximamente
                  </span>
                  <Building2 size={18} className="text-slate-500" />
                </div>

                <div>
                  <h3 className="font-[var(--font-mono)] text-white text-lg font-bold uppercase tracking-wider">
                    OPERACIONES / GRUPOS
                  </h3>
                  <p className="text-xs font-[var(--font-mono)] text-slate-400 mt-1">
                    Lista de espera (&gt;2 locales)
                  </p>
                </div>

                <div className="pt-3 border-t border-white/10">
                  <div className="flex items-baseline gap-2">
                    <span className="text-3xl font-black text-slate-200">{getOperationsPrice()} €</span>
                    <span className="text-xs font-[var(--font-mono)] text-slate-400">/ mes + IVA</span>
                  </div>
                  <p className="text-[11px] font-[var(--font-mono)] text-slate-500 mt-1">
                    249 € mensual · 219 € semestral · 199 € anual (+ IVA)
                  </p>
                </div>

                <div className="space-y-2.5 pt-2 font-[var(--font-mono)] text-xs text-slate-400">
                  <div className="flex items-start gap-2.5">
                    <Check size={15} className="text-[#7C3AED] shrink-0 mt-0.5" />
                    <span>Gestión multi-sucursal (&gt;2 locales / varios CIF)</span>
                  </div>
                  <div className="flex items-start gap-2.5">
                    <Check size={15} className="text-[#7C3AED] shrink-0 mt-0.5" />
                    <span>Escandallos técnicos avanzados por plato</span>
                  </div>
                  <div className="flex items-start gap-2.5">
                    <Check size={15} className="text-[#7C3AED] shrink-0 mt-0.5" />
                    <span>Consolidación ejecutiva de grupo</span>
                  </div>
                </div>
              </div>

              <div className="pt-6">
                <button
                  type="button"
                  disabled
                  aria-disabled="true"
                  className="w-full py-3 px-4 border border-white/10 bg-white/5 text-slate-400 font-[var(--font-mono)] text-xs uppercase font-bold cursor-not-allowed"
                >
                  Próximamente — Lista de espera (&gt;2 locales)
                </button>
              </div>
            </div>
          </div>
        </section>

        {/* Legal Footer (Lemon Squeezy Compliance) */}
        <footer className="border-t border-[#ccff00]/20 bg-[#070708] font-[var(--font-mono)] pt-12 pb-8 px-6 mt-12 relative overflow-hidden">
          <div className="max-w-6xl mx-auto flex flex-col md:flex-row justify-between items-start gap-12 md:gap-8">
            {/* Column 1: Brand & Contact */}
            <div className="flex flex-col gap-4">
              <div className="flex items-center gap-2 mb-2 text-[#ccff00] opacity-80">
                <SimbionteLogo showText={false} className="w-6 h-6 rounded-sm opacity-80 grayscale" />
                <span className="font-bold tracking-widest uppercase text-lg">Simbionte</span>
              </div>
              <p className="text-xs text-slate-400">Software CFO Virtual B2B para Hostelería.</p>
              <div className="mt-2 text-xs text-slate-300">
                <strong className="text-[#ccff00] uppercase opacity-80">Soporte técnico:</strong>
                <br />
                <a href="mailto:info@simbionte.net" className="hover:text-[#ccff00] transition-colors mt-1 inline-block">info@simbionte.net</a>
              </div>
            </div>

            {/* Column 2: Legal Links */}
            <div className="flex flex-col gap-3 text-xs text-slate-400">
              <span className="text-[#ccff00]/60 uppercase tracking-widest font-bold mb-1">Legal</span>
              <Link href="/terminos" className="hover:text-[#ccff00] transition-colors">Términos y Condiciones</Link>
              <Link href="/privacidad" className="hover:text-[#ccff00] transition-colors">Política de Privacidad</Link>
              <Link href="/reembolsos" className="hover:text-[#ccff00] transition-colors">Política de Reembolso y Cancelación</Link>
            </div>

            {/* Column 3: Compliance & Lemon Squeezy */}
            <div className="flex flex-col gap-4 max-w-xs text-left">
              <span className="text-[#ccff00]/60 uppercase tracking-widest text-xs font-bold">Confianza B2B</span>
              <div className="p-3 border border-[#ccff00]/20 bg-[#ccff00]/5 flex items-start gap-3">
                <Shield size={20} className="text-[#ccff00]/80 shrink-0" />
                <p className="text-xs text-slate-300 leading-relaxed">
                  Pagos procesados de forma segura por <strong className="text-white">Lemon Squeezy</strong>.
                </p>
              </div>
            </div>
          </div>

          {/* Descargo Regulatorio Obligatorio */}
          <div className="mt-12 pt-6 border-t border-[#ccff00]/10 max-w-6xl mx-auto">
            <p className="text-[11px] text-slate-400 leading-relaxed font-sans">
              <strong className="text-[#ccff00]/80 uppercase font-mono tracking-wider">Descargo Regulatorio:</strong> Simbionte Sandbox es un entorno de simulación algorítmica y demostración comercial. Los datos, proyecciones financieras y métricas proyectadas son modelos cuantitativos con fines estrictamente ilustrativos y no constituyen asesoramiento contable, fiscal, de auditoría o financiero regulado bajo ninguna jurisdicción.
            </p>
          </div>

          <div className="mt-6 pt-4 border-t border-white/5 max-w-6xl mx-auto flex flex-col md:flex-row justify-between items-center gap-4 text-[10px] text-slate-500 uppercase">
            <p className="text-center md:text-left leading-relaxed">
              Simbionte es una marca comercial operada por Celeste Global Ventures LLC.<br className="hidden md:block"/>
              14037 Fairway Island Dr, Apt 231, Orlando, FL 32837, USA.
            </p>
            <p className="tracking-widest opacity-60">
              © 2026 Celeste Global Ventures LLC. Todos los derechos reservados.
            </p>
          </div>
        </footer>
      </main>

      {/* Floating Action Button */}
      <div className="fixed bottom-8 right-8 z-30">
        <Link
          href={demoHref}
          aria-label="Probar Simulador Interactivo"
          className="w-16 h-16 bg-[#ccff00] rounded-full shadow-[0_0_30px_rgba(204,255,0,0.4)] flex items-center justify-center border-4 border-[#0f0f11] hover:scale-110 transition-transform"
        >
          <MessageSquare className="text-black" size={28} />
        </Link>
      </div>

    </div>
  );
}
