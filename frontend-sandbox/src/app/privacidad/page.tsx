import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowLeft, Shield, Lock, Eye, FileText } from 'lucide-react';
import { SimbionteLogo } from '@/components/SimbionteLogo';

export const metadata: Metadata = {
  title: 'Política de Privacidad | Simbionte',
  description:
    'Política de privacidad y protección de datos conforme al RGPD de Simbionte (www.simbionte.net y app.simbionte.net), operado por Celeste Global Ventures LLC.',
};

export default function PrivacidadPage() {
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
            <Shield size={12} />
            Protección de Datos & RGPD
          </div>
          <h1 className="text-3xl md:text-4xl font-extrabold text-white tracking-tight">
            Política de Privacidad
          </h1>
          <p className="text-sm font-mono text-zinc-400">
            Última actualización: Noviembre 2026 | Versión 3.0
          </p>
        </div>

        {/* Regulatory Disclaimer Callout */}
        <div className="p-4 border border-[#ccff00]/30 bg-[#ccff00]/5 rounded-lg space-y-2">
          <div className="flex items-center gap-2 text-xs font-mono font-bold text-[#ccff00] uppercase tracking-wider">
            <Lock size={14} />
            Alcance Dual y Descargo Regulatorio (www.simbionte.net &amp; app.simbionte.net)
          </div>
          <p className="text-xs text-zinc-300 leading-relaxed">
            La presente Política de Privacidad aplica íntegramente tanto al entorno comercial y simulador Sandbox (<strong className="text-white">www.simbionte.net</strong>) como a la aplicación web SaaS en producción (<strong className="text-white">app.simbionte.net</strong>). Ni las proyecciones ilustrativas del Sandbox ni los análisis automatizados generados por el CFO Virtual IA en producción constituyen asesoramiento contable, fiscal, financiero o de auditoría regulada bajo ninguna jurisdicción.
          </p>
        </div>

        {/* Content Sections */}
        <div className="space-y-8 text-sm leading-relaxed text-zinc-300">
          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">01.</span> Responsable del Tratamiento y Ámbito
            </h2>
            <div className="bg-zinc-900/60 p-4 border border-zinc-800 rounded-md font-mono text-xs text-zinc-300 space-y-1">
              <p><strong className="text-white">Identidad:</strong> Celeste Global Ventures LLC</p>
              <p><strong className="text-white">Dirección:</strong> 14037 Fairway Island Dr, Apt 231, Orlando, FL 32837, USA</p>
              <p><strong className="text-white">Contacto DPO / Privacidad:</strong> info@simbionte.net</p>
              <p><strong className="text-white">Dominios cubiertos:</strong> https://www.simbionte.net (Sandbox) y https://app.simbionte.net (Aplicación SaaS)</p>
              <p><strong className="text-white">Actividad:</strong> Desarrollo y licenciamiento de software B2B para restauración y hostelería</p>
            </div>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">02.</span> Datos Recopilados y Finalidad según Entorno
            </h2>
            <p>
              En función de si interactúa con el entorno demostrativo Sandbox o con su cuenta operativa en la plataforma SaaS, recopilamos y tratamos únicamente las categorías de datos necesarias para prestar el servicio B2B solicitado:
            </p>

            <div className="space-y-4 pt-1">
              <div className="bg-zinc-900/40 p-4 border border-zinc-800 rounded-md space-y-2">
                <h3 className="text-xs font-mono font-bold text-[#ccff00] uppercase tracking-wider">
                  A) Entorno Sandbox y Landing (www.simbionte.net)
                </h3>
                <ul className="list-disc list-inside space-y-1 pl-1 text-zinc-300">
                  <li><strong className="text-white">Nombre y apellidos del representante</strong> (personalización de simulaciones e informes).</li>
                  <li><strong className="text-white">Nombre comercial del restaurante o grupo</strong> (adaptación del modelo de costes).</li>
                  <li><strong className="text-white">Teléfono / WhatsApp corporativo</strong> (envío del reporte de simulación y seguimiento comercial).</li>
                  <li><strong className="text-white">Canal de referencia y parámetros UTM opcionales</strong> así como valoraciones voluntarias en el simulador (métricas internas de producto).</li>
                </ul>
              </div>

              <div className="bg-zinc-900/40 p-4 border border-zinc-800 rounded-md space-y-2">
                <h3 className="text-xs font-mono font-bold text-[#ccff00] uppercase tracking-wider">
                  B) Plataforma SaaS en Producción (app.simbionte.net)
                </h3>
                <ul className="list-disc list-inside space-y-1.5 pl-1 text-zinc-300">
                  <li><strong className="text-white">Datos de cuenta, onboarding y perfil B2B:</strong> correo electrónico profesional, nombre y apellidos, rol asignado (<code className="text-zinc-200">OWNER</code> o <code className="text-zinc-200">STAFF</code>), teléfono/WhatsApp para notificaciones operativas, nombre del establecimiento, dirección/ciudad/país, <code className="text-zinc-200">CIF/NIF</code> opcional del local, última dirección IP de acceso para auditoría de seguridad y comentarios opcionales de soporte o feedback.</li>
                  <li><strong className="text-white">Inicio de sesión con Google (Google OAuth 2.0):</strong> cuando elige registrarse o acceder mediante Google, solicitamos únicamente los permisos mínimos (<code className="text-zinc-200">openid</code>, <code className="text-zinc-200">email</code> y <code className="text-zinc-200">profile</code>) para recibir su correo electrónico verificado, nombre e identificador de cuenta Google con el fin exclusivo de autenticar o vincular su cuenta en Simbionte.</li>
                  <li><strong className="text-white">Passkeys / WebAuthn (autenticación biométrica en dispositivo):</strong> almacenamos exclusivamente el identificador criptográfico de credencial (<code className="text-zinc-200">credential_id</code>), la clave pública asociada y el contador de firma digital. Sus datos biométricos (Face ID, Touch ID o huella dactilar) permanecen siempre en el enclave seguro de su propio dispositivo y nunca se transmiten ni almacenan en los servidores de Simbionte.</li>
                  <li><strong className="text-white">Datos operativos, contables, bancarios y TPV (B2B):</strong> facturas y albaranes cargados en PDF o imagen para extracción OCR, costes de personal, inventario y mermas, alertas operativas y de control fiscal interno (Anti-HERMES), movimientos bancarios sincronizados bajo su autorización mediante Open Banking (<strong>Plaid</strong> / PSD2) y registros de ventas o tickets importados de sus terminales TPV (<strong>Ágora</strong>, <strong>Square</strong>, <strong>Poster POS</strong>, <strong>Redsys</strong>, <strong>Lightspeed</strong> o carga manual CSV).</li>
                  <li><strong className="text-white">Facturación y suscripción:</strong> metadatos del plan contratado, estado de renovación e identificador de cliente gestionados junto con <strong>Lemon Squeezy</strong> (Merchant of Record). Simbionte no almacena números completos de tarjeta bancaria.</li>
                </ul>
              </div>
            </div>

            <p className="text-xs text-zinc-400 mt-2">
              <strong>Bases Jurídicas (RGPD):</strong> Consentimiento explícito del interesado (Art. 6.1.a RGPD) para accesos demo, comunicaciones e integraciones opcionales; ejecución de contrato SaaS o medidas precontractuales (Art. 6.1.b RGPD); cumplimiento de obligaciones legales aplicables (Art. 6.1.c RGPD); e interés legítimo B2B en seguridad de la plataforma y prevención de fraude (Art. 6.1.f RGPD).
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">03.</span> Política de Uso Limitado de Datos de Google (Google API Services)
            </h2>
            <p>
              El uso y la transferencia por parte de Simbionte (<strong className="text-white">app.simbionte.net</strong>) de la información recibida desde las APIs de Google cumple estrictamente con la{' '}
              <strong className="text-white">Google API Services User Data Policy</strong>, incluidos los requisitos de <strong className="text-white">Uso Limitado (Limited Use)</strong>. En particular:
            </p>
            <ul className="list-disc list-inside space-y-1 pl-2 text-zinc-300">
              <li>Los datos obtenidos mediante Google OAuth (<code className="text-zinc-200">openid</code>, <code className="text-zinc-200">email</code>, <code className="text-zinc-200">profile</code>) se emplean únicamente para identificar, crear, autenticar y mantener su sesión de usuario en Simbionte.</li>
              <li>Simbionte no solicita acceso a su buzón de Gmail, archivos de Google Drive ni lista de contactos.</li>
              <li>Nunca vendemos datos obtenidos de Google, nunca los utilizamos para publicidad segmentada ni los transferimos para entrenar modelos generalizados de inteligencia artificial o aprendizaje automático.</li>
            </ul>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">04.</span> No Comercialización, Encargados y Transferencias Internacionales
            </h2>
            <p>
              Celeste Global Ventures LLC <strong className="text-white">no vende, alquila ni cede</strong> datos personales ni documentos financieros de clientes a terceros con fines publicitarios o comerciales. Sus datos solo se tratan por proveedores técnicos esenciales vinculados mediante acuerdos de encargado de tratamiento (DPA) y estrictas garantías de confidencialidad:
            </p>
            <ul className="list-disc list-inside space-y-1 pl-2 text-zinc-300">
              <li><strong className="text-white">Infraestructura cloud, bases de datos y caché:</strong> alojamiento seguro en Vercel, Railway y servicios gestionados de bases de datos PostgreSQL / Redis.</li>
              <li><strong className="text-white">Pagos y fiscalidad indirecta:</strong> <strong>Lemon Squeezy</strong> como Comerciante Registrado (Merchant of Record).</li>
              <li><strong className="text-white">Agregación financiera Open Banking (PSD2):</strong> <strong>Plaid</strong>, previa autorización explícita del titular de la cuenta bancaria.</li>
              <li><strong className="text-white">Procesamiento IA (OCR y CFO Virtual):</strong> APIs empresariales de inferencia (<strong>Google Gemini</strong> para extracción OCR documental y <strong>DeepSeek</strong> para análisis financiero contextual aislado por establecimiento), configuradas bajo procesamiento en tiempo real sin reutilización de facturas ni datos privados de clientes para entrenar modelos públicos.</li>
              <li><strong className="text-white">Notificaciones operativas y soporte:</strong> pasarelas SMTP transaccionales y automatización operativa (WhatsApp / n8n) para envío de alertas configuradas por el cliente.</li>
            </ul>
            <p className="text-xs text-zinc-400">
              Dado que Celeste Global Ventures LLC opera desde Estados Unidos y utiliza infraestructura distribuida globalmente, cuando exista una transferencia internacional de datos desde el Espacio Económico Europeo (EEE) o Reino Unido, se aplicarán las salvaguardas adecuadas conforme al RGPD (incluidas Cláusulas Contractuales Tipo de la Comisión Europea u otros mecanismos válidos equivalentes).
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">05.</span> Almacenamiento Local, Tokens de Sesión y Cookies Técnicas
            </h2>
            <p>
              Ni <strong className="text-white">www.simbionte.net</strong> ni <strong className="text-white">app.simbionte.net</strong> utilizan cookies publicitarias invasivas de seguimiento entre sitios. En <strong className="text-white">app.simbionte.net</strong> empleamos exclusivamente almacenamiento técnico en el navegador y caché de aplicación web progresiva (PWA) estrictamente necesarios para mantener la sesión autenticada mediante tokens JWT, validar el parámetro anti-CSRF durante el flujo OAuth (<code className="text-zinc-200">sessionStorage</code>) y habilitar el funcionamiento ágil de la interfaz.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">06.</span> Conservación y Medidas de Seguridad
            </h2>
            <p>
              Los leads capturados en el entorno Sandbox se conservan mientras exista interés comercial o precontractual activo hasta su supresión solicitada. En <strong className="text-white">app.simbionte.net</strong>, los datos de cuenta y documentación financiera se conservan mientras la suscripción o relación contractual permanezca activa y, posteriormente, bloqueados durante los plazos exigidos por obligaciones legales o defensa ante reclamaciones. Puede revocar en cualquier momento la vinculación de Google OAuth, Passkeys, cuentas bancarias de Plaid o integraciones TPV desde la configuración de su cuenta o escribiendo a soporte.
            </p>
            <p>
              Implementamos cifrado en tránsito mediante <strong className="text-white">HTTPS / TLS 1.3</strong> con cabeceras HSTS y aislamiento lógico estricto por establecimiento (<strong className="text-white">multi-tenant</strong>). Adicionalmente, los tokens de acceso bancario de Plaid y credenciales OAuth/API de terminales TPV almacenados en base de datos se protegen con cifrado en reposo <strong className="text-white">AES-256 (Fernet)</strong>, complementado con tokens JWT de vida corta con rotación y lista de revocación, sanitización frente a inyecciones y auditorías continuas de seguridad Shift-Left.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">07.</span> Derechos del Interesado (ARCO+ / RGPD)
            </h2>
            <p>
              Puede ejercer en cualquier momento sus derechos de acceso, rectificación, supresión, limitación del tratamiento, portabilidad, oposición y retirada del consentimiento enviando un correo electrónico con su petición a:
            </p>
            <div className="p-3 bg-zinc-900 border border-zinc-800 rounded font-mono text-xs">
              <a href="mailto:info@simbionte.net" className="text-[#ccff00] hover:underline">
                info@simbionte.net
              </a>
            </div>
            <p className="text-xs text-zinc-400">
              Asimismo, tiene derecho a presentar una reclamación ante la autoridad de control competente en materia de protección de datos (específicamente ante la <strong className="text-white">Agencia Española de Protección de Datos — AEPD</strong>, C/ Jorge Juan 6, 28001 Madrid) conforme al <strong className="text-white">RGPD (UE 2016/679)</strong> y la <strong className="text-white">LOPDGDD (LO 3/2018)</strong>.
            </p>
          </section>

          <section className="space-y-3 p-4 border border-[#ccff00]/25 bg-zinc-900/50 rounded-lg">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="text-[#ccff00] font-mono text-base">08.</span> Acuerdo de Encargo de Tratamiento de Datos (DPA · Art. 28 RGPD)
            </h2>
            <p>
              Respecto a las facturas, tickets, datos de proveedores y documentación operativa cargada por los restaurantes en <strong className="text-white">app.simbionte.net</strong> (incluido el <strong className="text-white">Programa Beta Cerrada de 60 días</strong>):
            </p>
            <ul className="list-disc list-inside space-y-1.5 pl-2 text-zinc-300">
              <li><strong className="text-white">Roles RGPD:</strong> El establecimiento titular (<code className="text-zinc-200">OWNER</code>) actúa como <strong className="text-white">Responsable del Tratamiento</strong>; Celeste Global Ventures LLC / Simbionte actúa como <strong className="text-white">Encargado del Tratamiento</strong> siguiendo exclusivamente sus instrucciones documentadas para prestar el servicio SaaS.</li>
              <li><strong className="text-white">Confidencialidad y no entrenamiento IA:</strong> los documentos OCR y análisis contextuales están aislados lógicamente por establecimiento (<code className="text-zinc-200">restaurant_id</code>) y se procesan mediante APIs empresariales (Google Gemini / DeepSeek) sin utilizarse para entrenar modelos fundacionales públicos.</li>
              <li><strong className="text-white">Medidas de seguridad y subencargados:</strong> cifrado en tránsito TLS 1.3, cifrado AES-256 (Fernet) en credenciales sensibles, control de acceso JWT con expiración corta, registro de auditoría y subencargados autorizados bajo garantías equivalentes (Railway, Vercel, almacenamiento S3, Google Gemini, DeepSeek y n8n/WhatsApp cuando el cliente utilice dicho canal).</li>
              <li><strong className="text-white">Brechas, transferencias y supresión:</strong> notificación sin dilación indebida (y dentro de las 72 horas aplicables según Art. 33 RGPD) ante incidentes de seguridad confirmados, cobertura mediante Cláusulas Contractuales Tipo (SCC) de la Comisión Europea para transferencias internacionales cuando proceda, y devolución o supresión segura de los archivos tras el cierre de la cuenta o finalización de la Beta, salvo conservación legal obligatoria.</li>
            </ul>
          </section>
        </div>

        {/* Legal Navigation Bar */}
        <div className="pt-8 border-t border-zinc-800 flex flex-wrap gap-4 text-xs font-mono">
          <Link href="/terminos" className="inline-flex items-center gap-1.5 text-zinc-400 hover:text-[#ccff00] transition-colors">
            <FileText size={14} /> Términos y Condiciones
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
