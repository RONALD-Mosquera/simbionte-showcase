import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowLeft, RefreshCw, Lock, Shield, FileText, CheckCircle2 } from 'lucide-react';
import { SimbionteLogo } from '@/components/SimbionteLogo';

export const metadata: Metadata = {
  title: 'Política de Reembolso y Cancelación | Simbionte',
  description: 'Términos de cancelación y política de reembolso de suscripciones B2B de Simbionte operado por Celeste Global Ventures LLC.',
};

export default function ReembolsosPage() {
  return (
    <div className="dark bg-[#0f0f11] text-slate-100 min-h-screen selection:bg-[#ccff00] selection:text-black">
      {/* Navigation */}
      <nav className="flex items-center justify-between p-6 border-b border-[#ccff00]/20 bg-[#0f0f11]/90 backdrop-blur-md sticky top-0 z-40">
        <div className="flex items-center gap-3">
          <Link href="/" className="flex items-center gap-2 group">
            <SimbionteLogo showText={false} className="w-8 h-8 rounded-md" />
            <span className="text-[#ccff00] text-lg font-bold tracking-tighter uppercase font-mono">
              Simbionte
            </span>
          </Link>
        </div>
        <Link
          href="/"
          className="inline-flex items-center gap-2 text-xs font-mono text-zinc-400 hover:text-[#ccff00] transition-colors uppercase tracking-widest"
        >
          <ArrowLeft size={14} />
          Volver al Inicio
        </Link>
      </nav>

      <main className="max-w-4xl mx-auto px-6 py-12 space-y-10">
        {/* Header */}
        <div className="space-y-4">
          <div className="inline-flex items-center gap-2 px-3 py-1 bg-[#ccff00]/10 border border-[#ccff00]/30 rounded-full text-[11px] font-mono text-[#ccff00] uppercase tracking-widest">
            <RefreshCw size={12} />
            Garantía & Cancelaciones B2B
          </div>
          <h1 className="text-3xl md:text-4xl font-extrabold text-white tracking-tight">
            Política de Reembolso y Cancelación
          </h1>
          <p className="text-sm font-mono text-zinc-400">
            Última actualización: Noviembre 2026 | Procesado vía Lemon Squeezy
          </p>
        </div>

        {/* Regulatory Disclaimer Callout */}
        <div className="p-4 border border-[#ccff00]/30 bg-[#ccff00]/5 rounded-lg space-y-2">
          <div className="flex items-center gap-2 text-xs font-mono font-bold text-[#ccff00] uppercase tracking-wider">
            <Lock size={14} />
            Ámbito Dual y Descargo Regulatorio (www.simbionte.net &amp; app.simbionte.net)
          </div>
          <p className="text-xs text-zinc-300 leading-relaxed">
            Esta política regula las suscripciones comerciales contratadas para <strong className="text-white">Simbionte OS (app.simbionte.net)</strong> y promovidas desde <strong className="text-white">www.simbionte.net</strong>. Tanto las simulaciones del entorno Sandbox como los informes analíticos del CFO Virtual IA en producción tienen fines informativos de gestión gerencial y no constituyen asesoramiento contable, fiscal o de auditoría regulada.
          </p>
        </div>

        {/* Content Sections */}
        <div className="space-y-8 text-sm leading-relaxed text-zinc-300">
          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">01.</span> Cancelación Transparente y sin Penalizaciones
            </h2>
            <p>
              En Simbionte creemos en la libertad operativa de cada negocio hostelero. Puede cancelar la renovación de su suscripción en cualquier momento, de forma instantánea y con un solo clic a través del portal de clientes de Lemon Squeezy o notificándolo a nuestro equipo de soporte (<a href="mailto:info@simbionte.net" className="text-[#ccff00] hover:underline">info@simbionte.net</a>).
            </p>
            <p>
              Al cancelar, mantendrá acceso íntegro a todas las funcionalidades contratadas hasta el último día del ciclo de facturación pagado (mensual, semestral o anual).
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">02.</span> Garantía de Activación B2B de 14 Días
            </h2>
            <p>
              Ofrecemos una <strong className="text-white">Garantía de Activación B2B de 14 días naturales</strong> a partir de la primera contratación en Lemon Squeezy para nuevos clientes del plan estándar <strong className="text-white">CFO PRO</strong>, válida exclusivamente bajo uso justo y razonable.
            </p>
            <div className="bg-zinc-900/60 p-4 border border-zinc-800 rounded-md space-y-2">
              <div className="flex items-center gap-2 text-xs font-mono text-[#ccff00]">
                <CheckCircle2 size={16} /> Requisitos y condiciones antifraude para el reembolso:
              </div>
              <ul className="list-disc list-inside space-y-1 text-xs text-zinc-300 pl-2">
                <li>Solicitar el reembolso por correo electrónico a <code className="text-[#ccff00]">info@simbionte.net</code> dentro de los primeros 14 días naturales, indicando el número de pedido o correo de Lemon Squeezy.</li>
                <li>Uso justo y razonable: <strong className="text-white">sin extracción ni exportación masiva de datos y sin superar 30 documentos OCR procesados</strong> (facturas y albaranes).</li>
                <li><strong className="text-white">Máximo 1 reembolso por CIF / local / número de WhatsApp</strong> (controlado mediante registro antifraude).</li>
                <li>Al procesarse el reembolso, se ejecuta la <strong className="text-white">revocación inmediata de la conexión bancaria PSD2 (Open Banking)</strong> y la desactivación de la licencia PRO.</li>
              </ul>
            </div>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">03.</span> Procesamiento del Reembolso
            </h2>
            <p>
              Una vez aprobada la solicitud de reembolso, Lemon Squeezy emitirá la devolución directamente al método de pago original (tarjeta de crédito, débito o Apple Pay). El abono suele verse reflejado en su extracto bancario en un plazo estimado de 3 a 7 días hábiles según la entidad emisora.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">04.</span> Planes Enterprise o a Medida
            </h2>
            <p>
              Los servicios personalizados para cadenas o grupos hosteleros con integraciones dedicadas de TPV/ERP, ingestión bespoke o desarrollos a medida se rigen por los términos estipulados en su Acuerdo de Nivel de Servicio (SLA) específico y no están sujetos a devoluciones automáticas.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">05.</span> Canal de Asistencia Directa
            </h2>
            <p>
              Para cualquier consulta sobre facturas comerciales con NIF/CIF, actualización de tarjetas o soporte en cancelaciones, nuestro equipo de atención contable responde en menos de 24 horas laborables en:
            </p>
            <div className="p-3 bg-zinc-900 border border-zinc-800 rounded font-mono text-xs">
              <a href="mailto:info@simbionte.net" className="text-[#ccff00] hover:underline">
                info@simbionte.net
              </a>
            </div>
          </section>
        </div>

        {/* Legal Navigation Bar */}
        <div className="pt-8 border-t border-zinc-800 flex flex-wrap gap-4 text-xs font-mono">
          <Link href="/terminos" className="inline-flex items-center gap-1.5 text-zinc-400 hover:text-[#ccff00] transition-colors">
            <FileText size={14} /> Términos y Condiciones
          </Link>
          <span className="text-zinc-600">|</span>
          <Link href="/privacidad" className="inline-flex items-center gap-1.5 text-zinc-400 hover:text-[#ccff00] transition-colors">
            <Shield size={14} /> Política de Privacidad
          </Link>
        </div>
      </main>

      <footer className="border-t border-white/5 py-8 text-center text-[10px] font-mono text-zinc-500 uppercase tracking-widest">
        © 2026 Celeste Global Ventures LLC. Todos los derechos reservados.
      </footer>
    </div>
  );
}
