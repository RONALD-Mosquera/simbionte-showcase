# CONTEXTO MAESTRO DEL PROYECTO: SIMBIONTE (SaaS B2B Fintech)

## 1. LA EMPRESA Y NUESTRA MISIÓN (El ADN de Simbionte)
* **Nombre de la Compañía:** Simbionte.
* **Lo que hacemos ("CFO Militar con IA"):** Somos un **CFO Militar con IA** de analítica prescriptiva para hostelería en España que sustituye dashboards pasivos por órdenes directas ("Nudges") para proteger el margen del restaurante en tiempo real.
* **Semáforo Conductual de Nudges:**
  * 🔴 **Rojo:** Fuga activa, subida no autorizada o riesgo fiscal HERMES.
  * 🟠 **Naranja:** Desviación de margen o merma operativa.
  * 🟢 **Verde:** Capital protegido en euros + Health Score del local.
* **Escudo Técnico Anti-HERMES (2 Vectores):**
  1. **Motor Preventivo de Pre-Auditoría Fiscal AEAT:** Cruce continuo de cierres TPV, flujo bancario y facturas/albaranes bajo arquitectura de inmutabilidad. Simbionte actúa como pre-auditoría preventiva y **no es un SIF emisor de facturas Veri\*Factu** (responsabilidad exclusiva del TPV de origen).
  2. **Auditoría de Mermas y Subidas de Precios:** Control automatizado línea por línea sobre albaranes y facturas de proveedores para detectar sobrecostes ocultos y fugas de margen.
* **El Dolor "Humano" que resolvemos:** El gerente de hostelería sufre de *fatiga cognitiva* y estrés crónico. Nuestro software asume la carga mental financiera para que pueda volver a liderar a sus equipos de sala y cocina.
* **Cultura Interna y Tokens Visuales ("Premium Dark"):** Operamos con precisión militar, enfoque pragmático y apalancamiento en Inteligencia Artificial (Agentes) para hacer el trabajo de 10 personas con solo 2. Identidad visual estricta:
  * Negro Vacío (`#09090B`) — Lienzo principal.
  * Morado Eléctrico (`#7C3AED`) — Inteligencia Artificial.
  * Verde Neón (`#00FF66`) — Dinero salvado y margen protegido.
  * Rojo Alerta (`#EF4444`) — Peligro, fuga activa o riesgo fiscal.

## 2. MODELO DE SUSCRIPCIÓN, PAGOS Y MONETIZACIÓN DE LA PLATAFORMA
* **Pasarela de Suscripciones y Facturación Automática (MoR):** Lemon Squeezy actúa como nuestro Merchant of Record (MoR), gestionando de forma automatizada los cobros, la facturación automática, los impuestos/IVA aplicables y los chargebacks. Django escucha un webhook firmado con HMAC-SHA256 en `/api/v1/auth/webhooks/lemon-squeezy/` para activar y sincronizar el acceso en la plataforma (`is_pro=True`).
* **Plan Oficial Activo (`CFO PRO` — Precios Netos B2B `+ IVA`):**
  * **Mensual:** **149 €/mes + IVA**
  * **Semestral (Pago por adelantado):** **129 €/mes + IVA** (`774 € + IVA` cada 6 meses)
  * **Anual (Pago por adelantado):** **119 €/mes + IVA** (`1.428 € + IVA` al año)
  * *Estrategia:* Priorizar planes upfront (semestral y anual) para maximizar el Cash Collected y financiar la adquisición.
* **Plan Futuro en Lista de Espera (`OPERACIONES / GRUPOS` — Ticket futuro >2 locales):**
  * **249 €/mes + IVA** (`219 €` semestral / `199 €` anual `+ IVA`), incorporando escandallos de cocina avanzados y soporte multi-sucursal.
* **Modelo de Acceso y Conversión (Despliegue Escalonado):**
  * **Fase 1 (`Opción A Blindada`):** Cobro desde Día 1 en Lemon Squeezy bajo estado binario (`FREE` / `PRO`) + Garantía de Activación B2B de 14 días bajo uso justo (máx. 1 reembolso por CIF/WhatsApp, revocando la conexión bancaria de forma inmediata al procesar el reembolso).
  * **Fase 2 (`Opción B Diferenciada` — Implementada en Sprint 2):** Trial nativo de 7 días con tarjeta obligatoria (`0 €` inicial — nunca cargo/reembolso de `1 €`), cap duro de `30` documentos OCR/mes (`PRO_TRIAL`, `enforce`), control de histórico bancario inicial en trial (30 días) + Kill-Switch de revocación automática y bloqueo de exportaciones (`IsActivePaidPlan`, HTTP `403` `trial_export_locked`), aplicable exclusivamente en ciclos Mensual y Semestral mediante checkout API server-side (`POST /api/v1/finance/billing/checkout-session/`). **El plan Anual (`1.428 € + IVA`) mantiene siempre Cobro Día 1 (`CFO_PRO_ANNUAL_DIRECT`)**, y `TrialRegistry` inmutable bloquea re-trials por `tax_id_sha256` o `phone_sha256` aunque se elimine la cuenta.
* **Límites "Fair Use" y Alcance Actual:**
  * Estrictamente **1 Usuario = 1 Local (1 CIF) = 1 WhatsApp** (el soporte multi-sucursal para grupos de >2 locales queda diferido a un ticket futuro).
  * En fase `ON_TRIAL` (`PRO_TRIAL`), el límite operativo es de **30 documentos OCR/mes** con enforcement `"enforce"` (HTTP `402`); al confirmar pago `ACTIVE`, asciende automáticamente a **500 documentos OCR/mes** (facturas + albaranes) con `FAIR_USE_ENFORCEMENT = "warn"` al alcanzar el 80 % de cuota (400 documentos).
  * Validación documental en OCR por **conflicto explícito de CIF receptor** (nunca bloqueando tickets de caja o fruterías que carezcan de CIF receptor).

## 3. ARQUITECTURA TECNOLÓGICA Y SEGURIDAD
* **La Pila (Tech Stack):**
  * **Frontends reales (Next.js Monorepo — 3 módulos):**
    * `/frontend` (`:3000`): App PWA Core para el gerente (**Desplegado en Vercel**).
    * `/frontend-sandbox` (`:3001`): Landing SEO (`/`) + Simulador interactivo (`/demo`) con Soft Gate por WhatsApp (**Desplegado en Vercel**, unificado tras absorber la antigua app landing independiente).
    * `/frontend-admin` (`:3002`): Panel God Mode para el CEO (**Pendiente de despliegue en Vercel**); incluye la vista aislada `/sales-rep` para el rol acotado `SALES_REP` (sin PII ni privilegios `ADMIN_SIMBIONTE`).
  * **Backend Django + Motor IA Real:**
    * **Sistema 1 (OCR Multimodal):** `gemini-flash-lite-latest` / `gemini-3.1-flash-lite` para extracción estructurada de facturas, albaranes y tickets.
    * **Sistema 2 (Auditoría Causal & Chat CFO):** `deepseek-flash` (ventana plana 1M; Claude Sonnet retirado).
    * **Gobernanza RAG y Coste:** RAG relacional estrictamente aislado por `restaurant_id`, Prompt Caching XML por prefijo (`AI_STATIC_RULES_VERSION`), techo `SAFE_INPUT_CEILING_TOKENS = 20_000` y presupuesto máximo `MONTHLY_BUDGET_EUR = 1.00 €/mes/local`.
    * **Almacenamiento `/media` en Producción:** Object Storage S3/Bucket (`simbionte-media` en Railway) vía `django-storages[s3]` + `boto3` (`S3Storage` con `addressing_style="virtual"`, `signature_version="s3v4"`, `default_acl=None`, `querystring_auth=True` y `file_overwrite=False` por inmutabilidad Anti-HERMES/GDPR), con fallback automático a `FileSystemStorage` en local y tests.
  * **Infraestructura (Estado Real de Despliegue):** Despliegue Híbrido (Estrategia CFO).
    * **Fase 1 Activa (Railway + Vercel):** **Railway** aloja la pila completa de backend, persistencia y automatización: servicio Django (`SIMBIONTE`), `celery-worker`, `celery-beat`, `Postgres`, `Redis`, Bucket S3 (`simbionte-media`) y orquestador `n8n`. **Vercel** aloja los frontends (`/frontend` y `/frontend-sandbox` ya desplegados; `/frontend-admin` pendiente de despliegue en Vercel).
    * **Fase 2 (Escalado):** Migración del backend a VPS Vultr (Docker) para eficientar costos fijos al superar el umbral mensual CFO.
  * **Automatización & Ops:** n8n en Railway (incluyendo `WF-05` `n8n_wf05_trial_retention_upgrade.json` para retención Día 5–6 y upgrade voluntario a Anual respetando ventanas horarias hosteleras `13:30–16:00` y `20:30–23:30` `Europe/Madrid`) y WhatsApp API corporativo.
* **Seguridad y Compliance (Anti-HERMES & GDPR):**
  * **Deslinde SIF Veri\*Factu:** Simbionte ejecuta pre-auditoría preventiva y no opera como Sistema Informático de Facturación (SIF) emisor Veri\*Factu.
  * **Inmutabilidad y Trazabilidad:** Registros `append-only`, huella criptográfica `file_sha256` en documentos/importaciones y borrado lógico (`is_removed=True`) en movimientos bancarios.
  * **Aislamiento y Cifrado:** Aislamiento multi-tenant estricto por `restaurant_id`, manejo riguroso de PII bajo GDPR y cifrado AES-256 fail-closed para credenciales e información sensible.
* **Integraciones Core (Open Banking PSD2 & TPVs en España):**
  * **Open Banking bajo patrón `BankProviderAdapter`:** **Plaid (Plaid Link PSD2)** como proveedor único y activo por defecto (`BANKING_DEFAULT_PROVIDER = "PLAID"`), replicando la experiencia directa tipo Revolut (autorización digital instantánea sin descarga de extractos manuales y tarjeta limpia de entidad conectada). **GoCardless** y la importación manual **Norma 43 (`.n43`)** quedan desactivados/ocultos en interfaz de usuario para eliminar fricción operativa y fallos de formato.
  * **TPVs del sector:** Ágora, Redsys, Square, Lightspeed, Poster POS y Revo (liderado por CIO para ingesta transaccional).

## 4. ESTRATEGIA DE CRECIMIENTO Y CANAL COMERCIAL
* **Adquisición (Embudo Orgánico + Canal Híbrido):**
  * Sin campañas de Paid Ads activas en esta fase; tracción apalancada en embudo orgánico (`/frontend-sandbox` con Landing SEO `/` y Simulador `/demo` bajo captura de **WhatsApp**) junto con un **Canal Híbrido Puerta Fría Subcontratado**.
  * El canal presencial se ejecuta mediante empresa externa subcontratada que gestiona íntegramente el cobro presencial u online de **150 €** en concepto de iniciación/formación inicial, operando de forma separada a la suscripción SaaS en Lemon Squeezy, rastreada mediante atribución `?rep=CODE` y visible sin PII para el rol `SALES_REP` en la vista aislada `/sales-rep` de `/frontend-admin`.
* **Retención & Onboarding (Customer Success):** Objetivo de lograr un **TTV < 24h** por **WhatsApp + n8n**, guiando al cliente hasta subir su primera factura real y resolver su primera alerta mediante secuencias automatizadas basadas en aversión a la pérdida, incluyendo `WF-05` (`n8n_wf05_trial_retention_upgrade.json`) para retención Día 5–6 y upgrade voluntario a Anual respetando ventanas horarias hosteleras (`13:30–16:00` y `20:30–23:30` `Europe/Madrid`).

## 5. REPORTE CORPORATIVO DE KPIs VITALES
* **Cash Collected:** Métrica preferida sobre el MRR, sostenida por cobros anuales/semestrales upfront.
* **Activation Rate & TTV:** Velocidad a la que experimentan el 1er Ahorro (objetivo `< 24h`).
* **Revenue per Employee:** Altamente apalancado en n8n e IA.
* **Tasa de Precisión OCR:** Esencial para no reventar soporte manual.

## 6. ESTRUCTURA DE LA "C-SUITE AUTÓNOMA" (Agentes)
Simbionte es dirigido por un orquestador central (`MD_SIMBIONTE`) que rutea tareas instantáneamente a 7 Roles C-Level. **La regla inquebrantable de este ecosistema:** Ningún agente posee todo este contexto quemado en su código; todos están condicionados a localizar dinámicamente el archivo `agentes/simbionte_master_plan.md` y leerlo en memoria RAM para sincronizar sus acciones al plan maestro de negocio.

## 7. REGISTRO DE HITOS Y ESTADO DE DESARROLLO
* **[INFRA-042] Despliegue Seguro de n8n (Completado):** Se integró el servicio de automatización `n8n` en el stack Docker principal (`backend/docker-compose.yml`) asegurando máxima eficiencia de recursos y cumplimiento DevSecOps.
  * **Anti-HERMES & Seguridad:** Los puertos expuestos (`db`, `redis`) fueron cerrados al exterior. La comunicación fluye estrictamente a través de la red `simbionte-network`. Los secretos se han refactorizado al archivo `.env`.
  * **Optimización VPS:** Se ajustó el límite de memoria del servicio `web` (Django) a 1024M, asegurando un despliegue OOM-Safe para absorber la carga de procesamiento sin caídas.
  * **Data Isolation:** n8n opera con su propia base de datos (`n8n_data`) y credenciales restringidas (`n8n_user`), listo para orquestar la ingesta OCR y las secuencias TTV vía WhatsApp.

* **[INFRA-043] Estrategia de Despliegue Evolutiva (Aprobación CFO):** Definido el plan de infraestructura híbrida. Fase 1: Despliegue del backend de pruebas en **Railway** (PaaS) para maximizar la agilidad del equipo y reducir horas DevOps en bootstrapping. Fase 2: Migración a entorno VPS puro en **Vultr** al superar un gasto variable mensual de ~$40-50 USD, consolidando costos fijos para proteger los márgenes.

* **[AI-044] Auditoría y Plan de Mejoras — Asistente Omnisciente Zero-Hallucination (Planificado / Aprobado por C-Suite):**
  * **Diagnóstico:** El chat PWA actual ([SimbionteChatDrawer.tsx](file:///home/ronald-dev/Documentos/proyectos/Simbionte/frontend/src/components/chat/SimbionteChatDrawer.tsx)) operaba desconectado del backend con respuestas simuladas y acoplado únicamente al módulo de Control de Horarios, mientras `CFOLLMAgent.chat()` carecía de endpoint expuesto y `RestaurantRAGService` ignoraba turnos, bancos, fiscalidad, alertas e inventario.
  * **Arquitectura Objetivo (Strict Data Grounding):** Transición a un motor **Deterministic Tool-First** (`CFOToolRegistry` con 8 herramientas read-only en Django ORM / `decimal.Decimal` + `BusinessContextOrchestrator`) para responder sobre **todos los datos reales del negocio** (Facturas OCR, TPV/POS unificado con Poster, Horarios/Eficiencia, Coste Laboral, Open Banking/Plaid, Fiscalidad Anti-HERMES/Alertas, Baseline 3M e Inventario/Escandallos/Mermas).
  * **Blindaje Anti-Alucinación, Zero Trust y GDPR:** Política de abstención determinista (`DataAvailabilityManifest` + `missing_data_cta`), citas obligatorias verificadas en BD (`[REF: Entidad#ID]` vía `PostGenerationGroundingVerifier`), aislamiento estricto Multi-Tenant e Intra-Tenant (`STAFF` bloqueado de nóminas, bancos y fiscalidad), sanitización Anti-Prompt Injection, `PIIScrubber` GDPR en tránsito y separación estricta entre datos verificados (`PROCESSED`/TPV) y `SELF_DECLARED_BASELINE`.
  * **Omnicanalidad y Latencia (`<3s`):** Chat PWA en tiempo real (`POST /api/v1/dashboard/chat/` con `thinking=False`), saneamiento de canales de ingesta (OCR `supplier_tax_id`/`unit`, Poster `POSReceipt`, signo Plaid) y flujos bidireccionales WhatsApp/n8n (WF-01 a WF-04 con HMAC-SHA256 y anti-replay).
  * **Documento Maestro de Ejecución:** `/home/ronald-dev/.gemini/antigravity/brain/159294a2-1e5e-4406-9334-7a7d051944ed/auditoria_y_plan_mejoras_asistente_simbionte.md`.

* **[PLAN-2026-11] Alineación Estratégica, Tarifaria y Técnica del Plan Maestro (Completado):** Actualización integral de `agentes/simbionte_master_plan.md` para sincronizar negocio, arquitectura y producto bajo una única fuente de verdad:
  * **Identidad, Producto y Compliance:** Formalización del posicionamiento "CFO Militar con IA", Semáforo Conductual de Nudges (🔴/🟠/🟢), Escudo Anti-HERMES en 2 vectores con deslinde expreso frente a SIF emisores Veri\*Factu y tokens visuales Premium Dark (`#09090B`, `#7C3AED`, `#00FF66`, `#EF4444`).
  * **Monetización y Fair Use:** Adopción de precios B2B `CFO PRO` (`149 €/mes`, `129 €/mes` semestral, `119 €/mes` anual `+ IVA`), lista de espera `OPERACIONES / GRUPOS` (`249 €/mes + IVA` para >2 locales), despliegue escalonado (`Opción A Blindada` -> `Opción B Diferenciada` condicional), regla estricta `1 Usuario = 1 Local (1 CIF) = 1 WhatsApp`, cuota de 500 documentos OCR/mes con `FAIR_USE_ENFORCEMENT = "warn"` al 80 % (400 docs) y validación OCR por conflicto explícito de CIF receptor.
  * **Stack Real, IA y Open Banking España:** Consolidación Next.js en 3 módulos reales (`:3000`, `:3001`, `:3002`), pipeline IA Sistema 1 (`gemini-flash-lite-latest` / `gemini-3.1-flash-lite`) + Sistema 2 (`deepseek-flash` 1M; Claude Sonnet retirado) con `AI_STATIC_RULES_VERSION`, `SAFE_INPUT_CEILING_TOKENS = 20_000` y `MONTHLY_BUDGET_EUR = 1.00 €/mes/local`, seguridad `append-only`/`file_sha256`/`is_removed=True`/AES-256 fail-closed, patrón `BankProviderAdapter` (GoCardless ex-Nordigen PSD2 primario + Norma 43 AEB + Plaid en stand-by) y canal híbrido puerta fría subcontratado (150 € iniciación, atribución `?rep=CODE`).

* **[SPRINT-01] Go-Live Core España, Open Banking PSD2 + Norma 43, Seguridad y Pricing 149€+IVA (Completado):**
  * **Gobernanza y Saneamiento (Fase 1.1):** Purga documental de `/frontend-landing`, `/frontend-legacy`, `FastAPI`, `basic-ftp`, `deploy.js`. Formalización de los 3 módulos Next.js (`:3000`, `:3001`, `:3002`), webhook Lemon Squeezy en `/api/v1/auth/webhooks/lemon-squeezy/`, stack IA dual y nuevo paquete `finance/services/banking/`.
  * **Criptografía Fail-Closed, Inmutabilidad Anti-HERMES y Deduplicación (Fase 1.2):**
    * `crypto.py`: política `SEC-05` estricta fail-closed en `DEBUG=False` (exige `CRYPTOGRAPHY_KEY`, prohíbe fallback silencioso a `SECRET_KEY`, `CryptoDecryptionError` seguro sin fuga de tokens corruptos).
    * Modelos `finance`: evolución de `BankConnection` (multi-proveedor, `oauth_reference`, `agreement_id`, rate-limit 4 syncs/24h), `BankTransaction` (`is_removed` soft-delete, `raw_remittance_info`, `source_hash`), `Invoice` (`file_sha256` pre-OCR, `recipient_tax_id`, `tax_match_status`, `document_type`, bloqueo de borrado en cascada y físico para facturas procesadas/conciliadas bajo `InvoiceImmutabilityError`, `_assert_invoice_mutable_locked` por PK y `select_for_update`).
    * Deduplicación binaria `file_sha256` en Web y WhatsApp (`200 OK duplicate` idempotente con reserva previa de cuota y purga de binarios en rollback).
  * **Open Banking España & Conexión Bancaria (Fase 1.3):**
    * Patrón `BankProviderAdapter`: `GoCardlessAdapter` como proveedor primario PSD2 en España (>95 bancos, `EndUserAgreement` 180d, guardia de 4 syncs/24h, callback anti-IDOR con `select_for_update()`, `revoke_connection()`).
    * `Norma43Parser`: importador estándar Cuaderno 43 AEB como alternativa Zero-SCA (cuadre de saldos por clave y registro, cálculo de fecha ISO según año fiscal, validación `413` por bytes reales e idempotencia `n43_<hash>`).
    * `SpanishBankTransactionNormalizer`: convención estándar contable española (`< 0` gasto, `> 0` ingreso) y categorización de liquidaciones TPV Redsys (`POS_SETTLEMENT`).
    * Frontend: `BankingCallbackView.tsx`, sincronización omnicanal con callback anti-race condition y selector de entidades españolas. Tarea Celery nocturna (03:00 AM) para sincronización automática.
  * **Motor IA, Fiscalidad y Conciliación Real (Fase 1.4):**
    * Reglas `anti_hermes_v1.md` v1.1.1: aceites de semillas al 10 %, oliva al 4 %, `AI_STATIC_RULES_VERSION = "1.1.1"`.
    * Extracción OCR no bloqueante: `recipient_tax_id` y `document_type` en `_OCR_PROMPT`; tickets/fruterías sin CIF receptor se marcan `MISSING_RECIPIENT` sin bloquearse; solo el conflicto explícito (`MISMATCH`) genera alerta crítica y se aísla de deducciones fiscales y métricas. Facturas simplificadas/albaranes (`DELIVERY_NOTE`) no desgravan IVA.
    * Conciliación real 1:1 `Invoice` ↔ `BankTransaction` en `ai_cfo.py` bajo `select_for_update()`, detección dinámica de subidas de precio (+15 % ventana 90d sin listas de palabras estáticas).
    * Métricas live en `MetricsService`: erradicación de los `0.0` hardcodeados en `has_live_data` (`aeat_weekly_reserve`, `weekly_savings`, `break_even_daily`, tendencias reales). Hardening `SEC-08` en RAG (sanitización de inputs y exclusión de facturas en conflicto).
  * **Suscripciones B2B, Fair Use y Canal Comercial (Fase 1.5):**
    * Merchant of Record Lemon Squeezy: `LemonSqueezyWebhookView` con blindaje `SEC-06` (HMAC safe, idempotencia, `GuaranteeRefundRegistry` con hashes SHA-256 para garantía 14 días y Kill-Switch PSD2 instantáneo en `order_refunded`, anti-takeover en cancelaciones).
    * Permisos y Fair Use: decorador `IsProPlan` en vistas financieras y chat IA; límite operativo 500 docs/mes con alerta `warn` al 80 %; endpoints `GET /finance/billing/usage/` y `POST /finance/billing/customer-portal/` (allowlist estricta).
    * Frontend comercial: tarifas oficiales `CFO PRO` (149€ / 129€ / 119€ `+ IVA`), banner de cuota y control de duplicados en escáner, integración con Lemon Squeezy Customer Portal, atribución pasiva `?rep=CODE` para red comercial subcontratada y eliminación definitiva del toggle obsoleto `+150€ / Presencial (Efectivo)`, de `register-cash-intent` y de mocks de costes.
  * **Certificación de Calidad y Cierre QA Gate (Fase 1.6):**
    * Suite backend integral en verde: **573 tests ejecutados exitosamente**, incluyendo las 3 suites TDD dedicadas (89 tests).
    * `makemigrations --check --dry-run`: 0 migraciones pendientes.
    * Frontends Next.js: compilación de producción limpia (`npm run build` en `/frontend`), Service Worker regenerado sin rutas residuales, `npm run lint` y `npx tsc --noEmit` con 0 errores en los 3 módulos (`frontend`, `frontend-sandbox`, `frontend-admin`).

* **[SPRINT-02] Opción B Diferenciada, Blindaje Anti-Re-Trial, Candados PRO_TRIAL, Orquestación WF-05 y Rol SALES_REP (Completado):**
  * **Identidad Única, Estados de Suscripción y `TrialRegistry` (Fase 2.1):**
    * `CustomUser.SubscriptionStatus` (`FREE`, `ON_TRIAL`, `ACTIVE`, `PAST_DUE`, `CANCELLED`, `EXPIRED`), `subscription_status`, `trial_ends_at`, `phone` en formato E.164 con `unique=True` (`null=True`) y throttles `AuthRegisterRateThrottle` / `AuthMutationRateThrottle` (`5/min`) + anti-enumeración en `RegisterSerializer`.
    * `TrialRegistry` inmutable (`tax_id_sha256`, `phone_sha256`, `first_trial_started_at`, `lemon_squeezy_subscription_id`) sin FKs destructivas, bloqueo de borrado (`TrialRegistryImmutabilityError` + señal `pre_delete`) y `record_trial()` seguro ante concurrencia con savepoints individuales.
    * Validador matemático AEAT (`backend/users/validators.py`) con dígitos ASCII `[0-9]` para DNI/NIF/NIE/CIF obligatorio en `CompleteRegistrationView`, e inmutabilidad del `tax_id` tras 1.ª factura procesada/conciliada o inicio de trial/PRO (`_RestaurantTaxIdValidationMixin` + `select_for_update()`). Migración `users/migrations/0008_trialregistry_customuser_subscription_status_and_more.py`.
  * **Checkout API Server-Side y Máquina de Estados (Fase 2.2):**
    * `backend/finance/services/lemonsqueezy_client.py` + `POST /api/v1/finance/billing/checkout-session/` (`BillingCheckoutSessionView`) con `LEMON_SQUEEZY_VARIANT_MAP` (`CFO_PRO_MONTHLY_TRIAL/DIRECT`, `CFO_PRO_SEMIANNUAL_TRIAL/DIRECT`, `CFO_PRO_ANNUAL_DIRECT`), consulta server-side de `TrialRegistry` y `GuaranteeRefundRegistry`, y eliminación de URLs estáticas `NEXT_PUBLIC_LS_VARIANT_*` en `/frontend/src/app/pricing/page.tsx` (`/?checkout=success` + onboarding obligatorio de `tax_id` en `authRouting.ts`).
    * `LemonSqueezyWebhookView`: manejo de `on_trial`, bloqueo contra promoción falsa desde `order_created` (`total=0`), revocación inmediata si cancela durante `ON_TRIAL`, y permisos `IsProPlan` (validación temporal *fail-closed* vía `is_active_pro_or_valid_trial`) e `IsActivePaidPlan`.
  * **Los 5 Candados Anti-Trampa y Kill-Switch GDPR/PSD2 (Fase 2.3):**
    * Cuota `PRO_TRIAL` (`30` docs/mes `"enforce"` -> `HTTP 402`, transición automática a `500` `"warn"` en `ACTIVE`) tanto en web como en `WhatsAppInvoiceUploadView` y `N8NWhatsAppChatWebhookView`.
    * `GoCardlessAdapter`: histórico acotado a `TRIAL_HISTORICAL_DAYS = 30` días en `ON_TRIAL` (`create_link_session` y `sync_transactions`), ampliándose a `180` días en `ACTIVE`.
    * Bloqueo de exportaciones en trial (`IsActivePaidPlan` -> `HTTP 403` `trial_export_locked`) en `InvoiceViewSet.export` (`/api/v1/finance/invoices/export/`) y `DashboardReportExportView` (`/api/v1/dashboard/export-report/`) con sanitización CSV CWE-1236 (`sanitize_csv_cell`, `CSVExportRenderer`).
    * Kill-Switch nocturno `revoke_expired_or_cancelled_trials_task` (`02:30` en `CELERY_BEAT_SCHEDULE`, antes de la sync de las `03:00`): respaldado por `CustomUser.has_paid_subscription` (migración con backfill `users/migrations/0009_customuser_has_paid_subscription.py`), revoca conexiones GoCardless/Plaid (`_scrub_revoked_connection`), desactiva Norma 43 y purga extractos `BankTransaction` no pagados preservando `Invoice` inmutables.
  * **Orquestación `n8n` WF-05, UI de Calibración y Rol Comercial `SALES_REP` (Fase 2.4):**
    * `dispatch_trial_retention_day5_task` (`ai_core/tasks.py`, `10:30` y `17:00` en `CELERY_BEAT_SCHEDULE`) + `n8n_wf05_trial_retention_upgrade.json`: resumen Día 5–6 con ahorro real desde `MetricsService._compute_weekly_savings` + facturas `PROCESSED`, firma HMAC-SHA256, anti-SSRF, exclusión de ventanas hosteleras (`13:30–16:00` y `20:30–23:30` `Europe/Madrid`) y CTA de upgrade voluntario a Anual (`1.428 € + IVA`).
    * UI `/frontend`: `TrialCalibrationBanner.tsx` en `Header.tsx` y `DocumentScanner.tsx` (*"Despliegue y Auditoría Inicial — Día X de 7 (Y / 30 docs de calibración)"*, cero menciones a *"Prueba gratis"*), `TrialExportLockedModal.tsx` conectado a `SmartQuadrant.tsx`, `history/page.tsx` y `page.tsx` (`apiGateway.ts` con paridad mock).
    * Rol `SALES_REP` (`users/migrations/0010_customuser_assigned_sales_rep_code_and_more.py`): `IsSalesRepRole` / `IsNotSalesRep`, endpoint sin PII `GET /api/v1/auth/sales-rep/conversions/` (`SalesRepConversionsView`), bloqueo `HTTP 403` en rutas admin/restaurante/facturas/TPV/billing y vista aislada `/sales-rep` en `/frontend-admin` (`AuthGuard.tsx`).
  * **Certificación de Calidad y Cierre QA Gate (Fase 2.5):**
    * `makemigrations --check --dry-run`: 0 migraciones pendientes.
    * Suite backend verificada: **594 tests totales verificados** (`554` tests en `users.tests billing.tests finance.tests ai_core.tests` con `OK`, `skipped=1` preexistente SQLite + `40` tests en `pos_integrations.tests` con `OK`), incluyendo las suites TDD del Sprint 2 (`test_sprint2_identity_trial_registry.py`, `test_billing_checkout.py`, `test_lemon_squeezy_webhook.py`, `test_sprint2_trial_locks.py`, `test_sprint2_wf05_retention.py` y `test_sprint2_sales_rep.py` — cubriendo bloqueo re-trial en `TrialRegistry`, `annual` siempre sin trial, cuota `30 -> 500`, `IsActivePaidPlan` en exportaciones y `revoke_expired_or_cancelled_trials_task`).
    * Frontends Next.js: `npm run lint && npx tsc --noEmit` con 0 errores en `/frontend` y `/frontend-admin`; validación JSON de `n8n_wf05_trial_retention_upgrade.json` OK y `0` apariciones de *"Prueba gratis"*.

* **[PLAN-2026-11-24] Restauración Exclusiva de Plaid Link (Modelo Revolut) y Ocultación de Norma 43 / GoCardless (Planificado):**
  * **Decisión Estratégica (Aprobada por Dirección):** Tras auditar el modelo Open Banking de Revolut (conexión digital directa mediante agregadores TPP sin descarga de ficheros manuales) y detectar fricción severa de clientes con la subida de extractos `.n43` (Norma 43), se aprueba retornar de forma exclusiva a **Plaid Link** como proveedor Open Banking activo y por defecto (`BANKING_DEFAULT_PROVIDER = "PLAID"`).
  * **Restauración Quirúrgica (Cero pérdida de código):** Se prohíbe un `git reset` a `55c8b13` (preservando los 57 commits de Lemon Squeezy, AI CFO, Anti-HERMES, `SALES_REP`, `n8n` WF-01..WF-05 y 594 tests). Se restaura la UI limpia en `/connect-bank` con tarjetas minimalistas estilo Revolut (referencia `a8c1b7c`) y apertura directa de Plaid Link desde `BottomNav.tsx`, ocultando completamente `.n43` y desactivando GoCardless en la UI de usuario.
  * **Plan de Ejecución para Nueva Sesión:** Documentado en [PLAN_RESTAURACION_PLAID_OPEN_BANKING.md](file:///home/ronald-dev/Documentos/proyectos/Simbionte/PLAN_RESTAURACION_PLAID_OPEN_BANKING.md).

* **[INFRA-045] Despliegue Activo en Producción (Railway + Bucket S3 `simbionte-media` + Vercel):**
  * **Pila Backend y Automatización en Railway:** Despliegue confirmado de los servicios `SIMBIONTE` (Django), `celery-worker`, `celery-beat`, `Postgres`, `Redis`, Bucket S3 (`simbionte-media`) y orquestador `n8n` en Railway.
  * **Persistencia `/media` Inmutable en Object Storage:** Integración de `django-storages[s3]` + `boto3` en `backend/config/settings.py` mediante `_build_storages(...)` (`S3Storage` con `addressing_style="virtual"`, `signature_version="s3v4"`, `default_acl=None`, `querystring_auth=True` y `file_overwrite=False` Anti-HERMES/GDPR), manteniendo `FileSystemStorage` como fallback determinista en entorno local y tests (`is_testing=True`).
  * **Frontends en Vercel:** `/frontend` (`:3000`) y `/frontend-sandbox` (`:3001`) confirmados como **desplegados en Vercel**; `/frontend-admin` (`:3002`) permanece **pendiente de despliegue en Vercel**.
