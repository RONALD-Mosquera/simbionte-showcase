# Simbionte — Plataforma SaaS B2B con Orquestación Multi-Agente, IA Dual (OCR + RAG) y Automatización n8n

> **Repositorio showcase limpio** (historial desde cero sin credenciales ni artefactos operativos) de la arquitectura de **Simbionte**, plataforma B2B orientada a hostelería independiente en España (`1 Usuario = 1 Local = 1 WhatsApp`).

---

## Arquitectura General

Monorepositorio compuesto por un backend central en **Python / Django + DRF**, tres aplicaciones **Next.js 16 (React 19, TypeScript, Tailwind CSS 4)**, flujos de automatización **n8n + WhatsApp** firmados con **HMAC-SHA256**, y una estructura organizativa **multi-agente (1+7)** documentada en [`agentes/`](./agentes).

```text
simbionte-showcase/
├── backend/                  # API Django + DRF, Celery, Redis, PostgreSQL, S3, IA Dual
│   ├── ai_core/              # Enrutador IA dual (Gemini OCR + DeepSeek RAG), cuotas y grounding
│   ├── billing/              # Fair use, techos mensuales de IA, concurrencia y retención trial
│   ├── finance/              # Facturas, escandallos/costes, Open Banking (Plaid) y Lemon Squeezy
│   ├── pos_integrations/     # Adaptadores e ingesta POS/TPV (Poster, Square, Ágora, Redsys)
│   ├── users/                # Auth JWT + WebAuthn, tenant isolation y consentimientos GDPR
│   └── utils/                # Cifrado AES-256/Fernet fail-closed y verificación HMAC M2M
├── frontend/                 # App PWA Core del gerente (Next.js 16 + React 19 + Recharts)
├── frontend-sandbox/         # Landing pública y simulador interactivo (/demo) con Zustand
├── frontend-admin/           # Panel interno de administración y observabilidad
├── agentes/                  # Orquestación multi-agente 1+7 (MD_SIMBIONTE + 7 roles C-Suite)
├── n8n_*.json                # 6 workflows n8n para WhatsApp, ingesta multimodal y retención
└── .github/workflows/ci.yml  # CI: Django check, Ruff, tests PostgreSQL 18, Next.js build, n8n
```

---

## Pilares Técnicos Destacados

### 1. Orquestación Multi-Agente (`1 + 7`)
En [`agentes/`](./agentes) reside la arquitectura de trabajo con **1 agente coordinador** (`MD_SIMBIONTE`) y **7 agentes especializados por área** (`CEO`, `CFO`, `CTO`, `CIO`, `COO`, `CMO`, `CHRO`) sincronizados sobre el documento maestro [`agentes/simbionte_master_plan.md`](./agentes/simbionte_master_plan.md) para coordinar desarrollo, reglas de negocio, seguridad y QA.

### 2. Motor de IA Dual (OCR + RAG aislado por cliente)
- **Sistema 1 — Extracción multimodal (OCR):** integración con **Google Gemini** (`google-genai`) en `backend/ai_core/` para lectura estructurada de facturas, tickets y albaranes (PDF/imagen con validación de tamaño, límite de páginas y timeout).
- **Sistema 2 — Asistente conectado a datos reales (RAG):** integración con **DeepSeek** con contexto estrictamente aislado por restaurante (`restaurant_id`), verificación de *grounding* (`grounding_verifier.py`), *prompt caching* y límites de tokens/presupuesto mensual por tenant (`token_budget.py`, `billing/`).

### 3. Backend, Pagos, Open Banking y Automatización
- **Core asíncrono:** Python 3.12, Django, Django REST Framework, PostgreSQL 18, Redis, Celery (`worker` + `beat`) y almacenamiento S3 (`django-storages` + `boto3`).
- **Integraciones:** sincronización bancaria con **Plaid**, suscripciones con **Lemon Squeezy** (webhooks firmados HMAC-SHA256) e integraciones TPV/POS.
- **Automatización n8n + WhatsApp (`n8n_*.json`):** 6 workflows para gateway entrante, ingesta multimodal de facturas por WhatsApp, orquestación conversacional, alertas proactivas y retención de prueba, validados con firmas HMAC-SHA256 y protección anti-replay/anti-SSRF.

### 4. Seguridad por Diseño y Pruebas Automáticas
- Configuración *fail-closed* para `SECRET_KEY` y `CRYPTOGRAPHY_KEY` (Fernet/AES-256) cuando `DEBUG=False`.
- Cifrado de credenciales sensibles en reposo, registros de auditoría `append-only`, huella `file_sha256` para control de duplicados y redacción automática de secretos en logs.
- Suite automatizada en `backend/` (>1.000 funciones de test entre `ai_core`, `billing`, `finance`, `pos_integrations` y `users`, incluyendo pruebas de concurrencia en PostgreSQL 18), *linting* con Ruff y pipeline completo en [`.github/workflows/ci.yml`](./.github/workflows/ci.yml).

---

## Puesta en Marcha Local (Desarrollo)

> Las plantillas `.env.example` contienen únicamente valores ficticios de ejemplo. Copia cada plantilla a `.env` / `.env.local` antes de arrancar.

### Backend + PostgreSQL + Redis (Docker Compose)
```bash
cd backend
cp .env.example .env
# Rellena las claves de prueba en backend/.env (SECRET_KEY, CRYPTOGRAPHY_KEY, POSTGRES_*, etc.)
docker compose up --build
```

### Frontends (Next.js 16)
```bash
# App principal (:3000)
cd frontend && cp .env.example .env.local && npm ci && npm run dev

# Landing + Simulador demo (:3001)
cd frontend-sandbox && npm ci && npm run dev -- -p 3001

# Panel Admin (:3003)
cd frontend-admin && cp .env.example .env.local && npm ci && npm run dev -- -p 3003
```

---

## Documentación Técnica Incluida
- [`SIMBIONTE_MAP.md`](./SIMBIONTE_MAP.md) — Mapa de dominios, módulos y reglas del monorepo.
- [`TECNOLOGIA.md`](./TECNOLOGIA.md) — Detalle de stack, dependencias, seguridad y despliegue.
- [`GUIA_CONEXION_TPV.md`](./GUIA_CONEXION_TPV.md) — Flujo de conexión e ingesta de TPV/POS.
- [`agentes/simbionte_master_plan.md`](./agentes/simbionte_master_plan.md) — Registro maestro de arquitectura y decisiones.
