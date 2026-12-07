# BILL OF MATERIALS (BoM) Y STACK TECNOLÓGICO
**Proyecto:** SIMBIONTE (CFO Militar con IA para Hostelería)
**Actualización:** Sincronizado con `agentes/simbionte_master_plan.md` (`[PLAN-2026-11]`)

Este documento dicta la lista exacta de materiales (Dependencias, Librerías, Servicios y Arquitecturas DevOps) utilizados de forma oficial en todo el pipeline de desarrollo y producción del proyecto Simbionte.

**Alcance Operativo Vigente:** Estrictamente **`1 Usuario = 1 Local (1 CIF) = 1 WhatsApp`**, con cuota Fair Use de 500 documentos OCR/mes (`FAIR_USE_ENFORCEMENT = "warn"` al 80 % / 400 documentos) y validación documental por conflicto explícito de CIF receptor.

---

## 1. Arquitectura Base (Core Stack)
Simbionte utiliza un patrón de **Monorepositorio Estricto**. La aplicación divide su ciclo de conversión, captación y valor a lo largo de **3 módulos reales de Next.js** en el frontal, administrados por un cerebro backend común en Django + DRF.

*   **/frontend (`:3000`):** App PWA Core para el gerente. Control de estado en cliente con persistencia, vinculación bancaria abierta, alertas Anti-HERMES, Chat CFO y métricas diarias mediante validación `is_pro`.
*   **/frontend-sandbox (`:3001`):** Landing SEO (`/`) + Simulador interactivo (`/demo`) unificado con Soft Gate por WhatsApp y checkout Lemon Squeezy para conversión a `CFO PRO`.
*   **/frontend-admin (`:3002`):** Panel God Mode para el CEO destinado a la orquestación global y vigilancia de la plataforma.
*   **/backend:** Motor lógico integral de APIs (100 % Django + DRF), enrutador IA dual, OCR multimodal, conciliación bancaria (`BankProviderAdapter`) y pre-auditoría preventiva Anti-HERMES en Python.

---

## 2. Backend (Motor Lógico & API)
Motor montado sobre Python (>= 3.12), 100 % **Django + Django REST Framework (DRF)**. Las dependencias base de `backend/requirements.txt` incluyen:

### Framework & Fundacional
*   **Django (`6.0.1`)**: Framework base ORM de todo el motor lógico backend de Simbionte.
*   **djangorestframework (`3.16.1`)**: Componente que da vida a las APIs RESTful.
*   **djangorestframework-simplejwt (`5.5.0`)**: Módulo estricto para expedición y rotación asimétrica de Access y Refresh tokens.
*   **django-cors-headers (`4.7.0`)**: Guardia de protección cruzada para permitir acceso a la API únicamente desde los orígenes autorizados (`app.simbionte.net`, `simbionte.net`, panel admin y localhosts de desarrollo).

### Base de Datos & Producción
*   **psycopg (`3.2.3`)**: Driver nativo oficial para acoplar PostgreSQL al ORM Django.
*   **dj-database-url (`2.3.0`)**: Inversión de dependencias para el parseo por URI en Railway / contenedores Docker.
*   **gunicorn (`23.0.0`)**: Servidor WSGI estable para producción.
*   **whitenoise (`6.9.0`)**: Sirve Static Files directamente sin requerir un proxy adicional al frente.
*   **python-dotenv (`1.0.1`)**: Cargador de variables de entorno (`.env`).
*   *(Opcional en CLI: `django-crontab` 0.7.1)*: Administrador OS nativo para tareas programadas en entornos Linux.

### Modelos Asíncronos, IA y Open Banking
*   **Pillow (`11.1.0`)**: Librería del motor OCR para conversión y preprocesado de imágenes y documentos (PDF/PNG/tickets).
*   **celery (`5.4.0`)** & **redis (`5.2.1`)**: Broker e infraestructura para procesamiento asíncrono de facturas, albaranes y conciliaciones sin bloquear las peticiones REST.
*   **Enrutador IA Dual (`google-genai` + conector DeepSeek; Anthropic Claude retirado):**
    *   **Sistema 1 (OCR Multimodal):** `gemini-flash-lite-latest` / `gemini-3.1-flash-lite` para extracción estructurada de facturas, albaranes y tickets.
    *   **Sistema 2 (Auditoría Causal & Chat CFO):** `deepseek-flash` (ventana plana 1M; Anthropic Claude Sonnet retirado del stack).
    *   **Gobernanza RAG y Coste:** RAG relacional estrictamente aislado por `restaurant_id`, Prompt Caching XML por prefijo (`AI_STATIC_RULES_VERSION`), techo `SAFE_INPUT_CEILING_TOKENS = 20_000` y presupuesto máximo `MONTHLY_BUDGET_EUR = 1.00 €/mes/local`.
*   **Open Banking (`BankProviderAdapter`):** Arquitectura desacoplada en `/backend/finance/services/banking/` con **GoCardless Bank Account Data (ex-Nordigen)** como proveedor primario PSD2 en España, **Importador Norma 43 (Cuaderno 43 AEB)** como fallback Zero-SCA para cuentas mancomunadas, y **Plaid (`plaid-python` `26.0.0`)** como proveedor secundario en stand-by internacional.

---

## 3. Frontend (UI/UX & Cliente)

### Nodos Principales de Renderizado (3 Módulos Next.js)
*   **Next.js (`16.1.3` en `/frontend` y `/frontend-sandbox` / `16.1.6` en `/frontend-admin`)**: Framework Full-Stack de React mediante *App Router* en los 3 módulos del monorepo.
*   **React & React-DOM (`19.2.3`)**: Motor JSX reactivo.
*   **next-pwa (`^5.6.0`)**: Transforma `/frontend` (`:3000`) en una PWA instalable para escritorio e iOS.

### Estilos, UI & "Premium Dark Flow"
Tokens visuales estrictos: Negro Vacío (`#09090B`), Morado Eléctrico (`#7C3AED`), Verde Neón (`#00FF66`) y Rojo Alerta (`#EF4444`).
*   **Tailwind CSS (`4.x`) y `@tailwindcss/postcss`**: Compilador de estilos modular para mantener la estética *Premium Dark*.
*   **tailwind-merge (`^3.4.0`)** & **clsx (`^2.1.1`)**: Gestores lógicos de utilidades de clases en componentes.
*   **framer-motion (`^12.27.1`)**: Orquestador de micro-animaciones.
*   **lucide-react (`^0.562.0` / `^0.577.0`)**: Catálogo iconográfico vectorial.
*   **@radix-ui/react-* (`dialog`, `switch`, `tooltip`)**: Primitivas accesibles para modales y controles de configuración.

### Estado, Lógica y APIs de Cliente
*   **zustand (`^5.0.10`)**: Gestión minimalista de estado global (auth en `/frontend`, guardián de ruta `/demo` en `/frontend-sandbox`).
*   **react-hook-form (`^7.71.1`)** & **zod (`^4.3.5`)** & **@hookform/resolvers**: Validación tipada de formularios (login, subida documental, onboarding).
*   **recharts (`^3.6.0` / `^3.8.0`)**: Motor SVG declarativo para métricas y flujo de caja.
*   **react-plaid-link (`^4.1.1`)**: Integración web-view para el conector secundario Plaid dentro del flujo `BankProviderAdapter`.
*   **sonner (`^2.0.7`)**: Sistema de notificaciones Toast no intrusivo.
*   **axios (`^1.13.6` en `/frontend-admin`)**: Cliente HTTP para el panel God Mode del CEO (el resto de módulos utilizan `fetch` tipado vía `api.ts`).
*   **Exportación estática (`/frontend-sandbox`)**: Compilación estática mediante `next.config.ts` (`output: 'export'` -> `/out`) para hosting estático.

---

## 4. APIs y Servicios Externos (Integraciones)
1.  **Open Banking (`BankProviderAdapter` — PSD2 & Zero-SCA):**
    *   **GoCardless Bank Account Data (ex-Nordigen — Primario ES):** Conectividad PSD2 con >95 bancos en España (incluyendo Banca de Empresas, Ruralvía y Cajamar).
    *   **Importador Norma 43 (Cuaderno 43 AEB — Fallback Zero-SCA):** Respaldo para cuentas mancomunadas o sin SCA directo.
    *   **Plaid (Secundario / Stand-by Internacional):** Conector secundario desacoplado bajo el mismo adaptador.
    *   *Integridad:* Movimientos bancarios con borrado lógico (`is_removed=True`), registros `append-only` y huella `file_sha256` en importaciones.
2.  **Motor IA (Enrutamiento Dual):**
    *   **OCR Multimodal:** `gemini-flash-lite-latest` / `gemini-3.1-flash-lite`.
    *   **CFO / Auditoría Causal:** `deepseek-flash` (ventana plana 1M; Anthropic Claude retirado).
3.  **Lemon Squeezy (Merchant of Record — MoR):** Gestiona cobros, facturación automática, IVA y chargebacks (`CFO PRO`). Django escucha webhooks firmados con HMAC-SHA256 en **`/api/v1/auth/webhooks/lemon-squeezy/`** para activar y sincronizar el acceso (`is_pro=True`).
4.  **Escudo Técnico Anti-HERMES & TPVs:** Motor preventivo de pre-auditoría fiscal AEAT (cruce de cierres TPV, flujo bancario y facturas/albaranes; **Simbionte no es un SIF emisor Veri\*Factu**) e integraciones TPV del sector (Ágora, Redsys, Square, Lightspeed, Poster POS y Revo).
5.  **n8n, WhatsApp API Corporativo & SMTP:** Orquestación de secuencias TTV (`< 24h`), ingesta bidireccional por WhatsApp y notificaciones transaccionales SMTP.

---

## 5. Infraestructura, Seguridad y DevOps (Target Environment)

### Estrategia de Despliegue Híbrido (CFO)
*   **Fase 1 (Bootstrapping):** Backend Django + PostgreSQL + Redis desplegado en **Railway (PaaS)** para máxima agilidad CI/CD.
*   **Fase 2 (Escalado):** Migración a **VPS Vultr (Docker)** para consolidar costes fijos, con límite de memoria del servicio `web` en `1024M` (OOM-Safe), red aislada `simbionte-network` y puertos internos (`db`, `redis`) cerrados al exterior.

### Automatización n8n & Seguridad
*   Servicio `n8n` integrado en `backend/docker-compose.yml` con base de datos aislada (`n8n_data` / `n8n_user`) y secretos gestionados en `.env`.
*   Aislamiento multi-tenant estricto por `restaurant_id`, cumplimiento GDPR (`PIIScrubber` en tránsito) y cifrado AES-256 fail-closed para credenciales e información sensible.

### Frontend Hosting & Dominios
*   `/frontend` (`:3000`): `https://app.simbionte.net` (App PWA Core para el gerente).
*   `/frontend-sandbox` (`:3001`): `https://simbionte.net` (Landing SEO `/` + Simulador interactivo `/demo`).
*   `/frontend-admin` (`:3002`): Panel God Mode del CEO (acceso interno restringido).

### Cron Jobs del Motor Productivo
Sincronización nocturna automatizada (`manage.py sync_all_banks` vía Celery Beat / `django-crontab`) invocando `BankProviderAdapter` para conciliar movimientos bancarios, TPVs y facturas mientras el local descansa.
