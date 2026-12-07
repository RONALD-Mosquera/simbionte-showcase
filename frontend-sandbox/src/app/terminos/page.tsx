import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowLeft, FileText, Lock, Shield, Eye } from 'lucide-react';
import { SimbionteLogo } from '@/components/SimbionteLogo';

export const metadata: Metadata = {
  title: 'Términos y Condiciones | Simbionte',
  description:
    'Términos de servicio, licencia B2B y condiciones de uso de Simbionte (www.simbionte.net y app.simbionte.net), operado por Celeste Global Ventures LLC.',
};

export default function TerminosPage() {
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
            <FileText size={12} />
            Acuerdo Legal de Servicio B2B
          </div>
          <h1 className="text-3xl md:text-4xl font-extrabold text-white tracking-tight">
            Términos y Condiciones de Uso
          </h1>
          <p className="text-sm font-mono text-zinc-400">
            Última actualización: Noviembre 2026 | Operado por Celeste Global Ventures LLC
          </p>
        </div>

        {/* Regulatory Disclaimer Callout */}
        <div className="p-4 border border-[#ccff00]/30 bg-[#ccff00]/5 rounded-lg space-y-2">
          <div className="flex items-center gap-2 text-xs font-mono font-bold text-[#ccff00] uppercase tracking-wider">
            <Lock size={14} />
            Ámbito Dual y Descargo Regulatorio (www.simbionte.net &amp; app.simbionte.net)
          </div>
          <p className="text-xs text-zinc-300 leading-relaxed">
            Estos Términos rigen tanto el entorno demostrativo <strong className="text-white">Simbionte Sandbox (www.simbionte.net)</strong> como la plataforma SaaS operativa <strong className="text-white">Simbionte OS (app.simbionte.net)</strong>. Ni las simulaciones ilustrativas del Sandbox ni los informes OCR, alertas fiscales o análisis del CFO Virtual IA constituyen asesoramiento contable, fiscal, financiero o de auditoría regulada bajo ninguna jurisdicción.
          </p>
        </div>

        {/* Content Sections */}
        <div className="space-y-8 text-sm leading-relaxed text-zinc-300">
          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">01.</span> Entidad Titular y Ámbito de Aplicación
            </h2>
            <p>
              El presente contrato regula el acceso y la utilización de los servicios digitales de Simbionte —incluyendo el portal comercial y Sandbox en <strong className="text-white">https://www.simbionte.net</strong> y la aplicación web en producción en <strong className="text-white">https://app.simbionte.net</strong>—, comercializados y operados internacionalmente por <strong className="text-white">Celeste Global Ventures LLC</strong>, sociedad constituida en el Estado de Florida, Estados Unidos (14037 Fairway Island Dr, Apt 231, Orlando, FL 32837, USA; correo de contacto: <a href="mailto:info@simbionte.net" className="text-[#ccff00] hover:underline">info@simbionte.net</a>).
            </p>
            <p>
              El servicio está concebido exclusivamente como una solución B2B destinada a profesionales, empresarios, restaurantes, franquicias y grupos del sector hostelero. Al registrarse, acceder o contratar un plan, el usuario declara actuar en calidad de profesional o representante autorizado de una entidad empresarial.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">02.</span> Registro, Cuentas y Autenticación en app.simbionte.net
            </h2>
            <p>
              Para operar en <strong className="text-white">app.simbionte.net</strong>, el cliente debe completar el proceso de registro y onboarding corporativo facilitando información veraz y actualizada sobre el titular (<code className="text-zinc-200">OWNER</code>) y el establecimiento (nombre comercial, teléfono/WhatsApp operativo y, en su caso, <code className="text-zinc-200">CIF/NIF</code>).
            </p>
            <p>
              El acceso puede efectuarse mediante <strong className="text-white">Google OAuth 2.0</strong>, credenciales <strong className="text-white">Passkeys / WebAuthn</strong> asociadas al dispositivo o contraseña tradicional. El titular <code className="text-zinc-200">OWNER</code> es responsable de la custodia de sus sesiones y dispositivos autorizados, de la gestión de permisos otorgados a su personal (<code className="text-zinc-200">STAFF</code>) y de notificar de inmediato a <a href="mailto:info@simbionte.net" className="text-[#ccff00] hover:underline">info@simbionte.net</a> cualquier sospecha de acceso no autorizado.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">03.</span> Licencia de Uso (Sandbox y SaaS) y Uso Justo (Fair Use)
            </h2>
            <p>
              Celeste Global Ventures LLC otorga al cliente una licencia limitada, no exclusiva, intransferible y revocable para acceder y utilizar la plataforma conforme a su entorno:
            </p>
            <ul className="list-disc list-inside space-y-1.5 pl-2 text-zinc-300">
              <li><strong className="text-white">Entorno Sandbox (www.simbionte.net):</strong> licencia gratuita de demostración y evaluación comercial mediante datos y escenarios simulados, sin procesamiento OCR real de documentos productivos.</li>
              <li><strong className="text-white">Plataforma SaaS (app.simbionte.net — Plan CFO PRO y Operaciones / Grupos):</strong> licencia de uso operativo vinculada al plan contratado. El <strong className="text-white">Plan CFO PRO estándar</strong> opera bajo la regla estricta <strong className="text-white">1 Usuario = 1 Local (1 CIF) = 1 WhatsApp</strong> y política de Uso Justo (<strong className="text-white">Fair Use</strong>) con hasta <strong className="text-white">500 documentos OCR/mes (facturas y albaranes)</strong>. Los grupos hosteleros multilocal (&gt;2 locales) o volúmenes superiores requieren contratación del plan <strong className="text-white">Operaciones / Grupos</strong> (próximamente) o acuerdo específico (SLA).</li>
            </ul>
            <p>
              Queda expresamente prohibido someter la plataforma a ingeniería inversa, explotación no autorizada de APIs o modelos de IA, scraping automatizado, reventa de acceso a terceros sin autorización, compartición indebida de una misma licencia entre distintos establecimientos o cualquier maniobra técnica para eludir cuotas de procesamiento.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">04.</span> Integraciones de Terceros (Open Banking, TPVs y Acceso Google)
            </h2>
            <p>
              <strong className="text-white">app.simbionte.net</strong> permite conectar cuentas bancarias mediante Open Banking / PSD2 (<strong className="text-white">Plaid</strong>), sistemas de punto de venta TPV (<strong className="text-white">Ágora</strong>, <strong className="text-white">Square</strong>, <strong className="text-white">Poster POS</strong>, <strong className="text-white">Redsys</strong>, <strong className="text-white">Lightspeed</strong>, <strong className="text-white">Revo</strong>) y autenticación con <strong className="text-white">Google</strong>.
            </p>
            <p>
              Al habilitar una integración, el cliente declara contar con legitimación empresarial y autorización suficiente sobre las cuentas bancarias, terminales TPV y datos vinculados. La sincronización en tiempo real está sujeta a la disponibilidad técnica de las APIs de dichos proveedores externos, y el cliente puede desvincular sus conexiones en cualquier momento desde la plataforma o solicitándolo a soporte.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">05.</span> Facturación, Pagos B2B y Cancelaciones
            </h2>
            <p>
              Las suscripciones comerciales de Simbionte (ciclo mensual, semestral o anual) y los servicios adicionales opcionales habilitados en checkout (como sesiones estratégicas de configuración inicial) son procesados por <strong className="text-white">Lemon Squeezy</strong>, quien actúa como Comerciante Registrado (<strong className="text-white">Merchant of Record</strong>).
            </p>
            <p>
              Al contratar una suscripción, el cliente acepta las condiciones de facturación de Lemon Squeezy respecto a divisas, renovación automática e impuestos de venta o IVA aplicables. La cancelación y las solicitudes de reembolso se rigen por nuestra{' '}
              <Link href="/reembolsos" className="text-[#ccff00] hover:underline">
                Política de Reembolso y Cancelación
              </Link>
              .
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">06.</span> Datos del Cliente y Deslinde Anti-HERMES / Veri*Factu
            </h2>
            <p>
              El cliente conserva todos los derechos de propiedad sobre las facturas, tickets TPV, movimientos bancarios y demás datos operativos cargados en <strong className="text-white">app.simbionte.net</strong>, concediendo a Celeste Global Ventures LLC únicamente una licencia técnica limitada para almacenar, cifrar, indexar en contexto aislado por establecimiento y procesar dicha información con el fin de prestar el servicio contratado.
            </p>
            <p>
              Simbionte emplea extracción documental OCR, modelos predictivos, el asistente CFO Virtual IA y reglas preventivas de detección de anomalías y márgenes (<strong className="text-white">Motor Anti-HERMES</strong>). Estas herramientas tienen carácter estrictamente asistencial e informativo para control gerencial interno: <strong className="text-white">Simbionte NO constituye un Sistema Informático de Facturación (SIF) certificado emisor de facturas bajo el Reglamento Veri*Factu (Real Decreto 1007/2023) ni bajo la Ley 11/2021 de medidas de prevención y lucha contra el fraude fiscal</strong>. Los registros manuales de Caja o Cierre Z introducidos por el cliente no tienen valor contable oficial AEAT, y el titular y su asesoría fiscal o contable conservan en exclusiva la obligación de verificar cifras, llevar libros oficiales y presentar autoliquidaciones tributarias.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">07.</span> Propiedad Intelectual y Suspensión del Servicio
            </h2>
            <p>
              Todos los algoritmos analíticos, arquitectura del sistema, reglas del Motor Anti-HERMES, lógica de extracción OCR, interfaces de usuario, marcas comerciales, logotipos y software subyacente son propiedad exclusiva de Celeste Global Ventures LLC y están protegidos por la legislación internacional de propiedad intelectual.
            </p>
            <p>
              Celeste Global Ventures LLC podrá suspender o dar por terminado el acceso ante impagos reiterados, abuso técnico de infraestructura, suplantación de identidad, uso fraudulento de datos bancarios o incumplimiento material de estos Términos.
            </p>
          </section>

          <section className="space-y-3 p-4 border border-[#ccff00]/25 bg-zinc-900/50 rounded-lg">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">Anexo Beta.</span> Programa Beta Cerrada (&ldquo;Beta Fundadores&rdquo; · 60 días)
            </h2>
            <p>
              Para los establecimientos invitados a la cohorte privada <strong className="text-white">Beta Fundadores</strong> aplican las siguientes condiciones específicas:
            </p>
            <ul className="list-disc list-inside space-y-1.5 pl-2 text-zinc-300">
              <li><strong className="text-white">Gratuidad sin tarjeta:</strong> acceso operativo gratuito durante <strong className="text-white">60 días naturales</strong> desde la activación manual de la cuenta, sin cargo automático ni requisito previo de tarjeta bancaria.</li>
              <li><strong className="text-white">Alcance experimental sin SLA comercial:</strong> el servicio se presta en régimen de validación temprana («tal cual»), sin compromiso de disponibilidad SLA comercial ni garantía de continuidad de módulos marcados como piloto (como Open Banking PSD2 o conectores TPV de terceros aún no homologados para el local).</li>
              <li><strong className="text-white">Cupo de seguridad Fair Use Beta:</strong> límite operativo de <strong className="text-white">150 documentos OCR/mes por establecimiento</strong> (facturas y albaranes), ajustable puntualmente por administración para pruebas de volumen, manteniéndose habilitadas las exportaciones CSV durante la Beta.</li>
              <li><strong className="text-white">Regla 1 Local = 1 CIF y fin de periodo:</strong> finalizados los 60 días, el acceso operativo se suspende automáticamente salvo contratación expresa de un plan comercial, preservándose los documentos ya procesados para su exportación o supresión conforme al Encargo de Tratamiento (DPA RGPD).</li>
            </ul>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">08.</span> Ley Aplicable, RGPD / LOPDGDD y Jurisdicción
            </h2>
            <p>
              Para los clientes y establecimientos participantes situados en <strong className="text-white">España y el Espacio Económico Europeo (EEE)</strong>, el tratamiento de datos personales y el Encargo de Tratamiento se regirán íntegramente por la normativa de la <strong className="text-white">Unión Europea y del Reino de España</strong>, en particular el <strong className="text-white">Reglamento (UE) 2016/679 (RGPD)</strong> y la <strong className="text-white">Ley Orgánica 3/2018 (LOPDGDD)</strong>, bajo supervisión de la Agencia Española de Protección de Datos (AEPD).
            </p>
            <p>
              En lo referente a las obligaciones mercantiles B2B con establecimientos operados en España, las partes buscarán solución amistosa previa y, salvo norma imperativa en contrario aplicable por territorio o materia de protección de datos en España/UE, se aplicará lo previsto en el acuerdo comercial vigente sin menoscabo de los derechos irrenunciables reconocidos por la legislación española y europea.
            </p>
          </section>
        </div>

        {/* Legal Navigation Bar */}
        <div className="pt-8 border-t border-zinc-800 flex flex-wrap gap-4 text-xs font-mono">
          <Link href="/privacidad" className="inline-flex items-center gap-1.5 text-zinc-400 hover:text-[#ccff00] transition-colors">
            <Shield size={14} /> Política de Privacidad
          </Link>
          <span className="text-zinc-600">|</span>
          <Link href="/reembolsos" className="inline-flex items-center gap-1.5 text-zinc-400 hover:text-[#ccff00] transition-colors">
            <Eye size={14} /> Política de Reembolso y Cancelación
          </Link>
        </div>
      </main>

      <footer className="border-t border-white/5 py-8 text-center text-[10px] font-mono text-zinc-500 uppercase tracking-widest">
        © 2026 Celeste Global Ventures LLC. Todos los derechos reservados.
      </footer>
    </div>
  );
}
