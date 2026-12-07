# SIMBIONTE: Mapa Maestro de Contexto

Este documento sirve como guía definitiva para todos los agentes de IA que trabajen en el monorepositorio "Simbionte". Define la estructura, el propósito de cada módulo, el stack tecnológico y las reglas de navegación, alineado con `agentes/simbionte_master_plan.md`.

## 1. Visión General

"Simbionte" es un ecosistema digital B2B Fintech ("CFO Militar con IA" para hostelería en España) compuesto por un backend central 100 % Django + DRF y 3 módulos Next.js interconectados en un monorepositorio estricto. Opera bajo el alcance vigente de **`1 Usuario = 1 Local (1 CIF) = 1 WhatsApp`**.

---

## 2. Mapa de Dominios y Carpetas

| Carpeta / Servicio | Propósito Arquitectónico | Puerto / URL y Estado (Producción) |
| :--- | :--- | :--- |
| `/backend` | API Central, Motor IA Dual, OCR, Anti-HERMES y Gestión de Datos (100 % Django + DRF) | **Desplegado en Railway**: `SIMBIONTE`, `celery-worker`, `celery-beat`, `Postgres`, `Redis`, Bucket S3 (`simbionte-media`) y orquestador `n8n` (Fase 2 -> `Vultr`) |
| `/backend/finance/services/banking/` | Paquete Open Banking bajo patrón `BankProviderAdapter` (`GoCardless` primario ES + `Norma 43` fallback Zero-SCA + `Plaid` secundario) | Interno Backend |
| `/frontend` | App PWA Core para el gerente (`1 Usuario = 1 Local (1 CIF) = 1 WhatsApp`) | `:3000` / `https://app.simbionte.net` (**Desplegado en Vercel**) |
| `/frontend-sandbox` | Landing SEO (`/`) + Simulador interactivo (`/demo`) unificado con Soft Gate por WhatsApp | `:3001` / `https://simbionte.net` (**Desplegado en Vercel**) |
| `/frontend-admin` | Panel God Mode para el CEO (orquestación global y vigilancia de la plataforma) | `:3002` / `[USO INTERNO]` (**Pendiente de despliegue en Vercel**) |

---

## 3. Reglas de Enrutamiento para Agentes

Para garantizar la integridad del código, sigue estas directivas al realizar cambios:

- **App PWA Core (Gerente)**: El núcleo operativo del usuario final se encuentra en `/frontend` (`:3000`). Mantener estricto el alcance `1 Usuario = 1 Local (1 CIF) = 1 WhatsApp`.
- **Landing SEO Pública y Simulador Demo**: Dirígete exclusivamente a `/frontend-sandbox` (`:3001`). La estructura principal SEO/ventas reside en `/` y el simulador interactivo protegido por Soft Gate de WhatsApp en `/demo`.
- **Panel God Mode (CEO)**: Si la tarea implica herramientas ejecutivas para el CEO, orquestación global o vigilancia de la plataforma, busca en `/frontend-admin` (`:3002`).
- **Lógica de Negocio, Motor IA, Webhooks y Base de Datos**: Cualquier cambio en modelos, serializadores, enrutamiento IA o endpoints (incluido el webhook MoR Lemon Squeezy en `/api/v1/auth/webhooks/lemon-squeezy/`) debe realizarse en `/backend`.
- **Open Banking y Conciliación Bancaria**: Toda integración o adaptador bancario (`BankProviderAdapter`) reside en `/backend/finance/services/banking/`.

---

## 4. Stack Tecnológico por Módulo

### Backend (`/backend`)

- **Core**: Python (>= 3.12) / Django 6.0.1 + Django REST Framework (DRF) 3.16.1
- **Base de Datos & Asíncrono**: PostgreSQL (Producción) / SQLite (Desarrollo), Celery 5.4 + Redis 5.2
- **Motor IA (Enrutador Dual)**:
  - **Sistema 1 (OCR Multimodal)**: `gemini-flash-lite-latest` / `gemini-3.1-flash-lite` (vía `google-genai`) para extracción estructurada de facturas, albaranes y tickets.
  - **Sistema 2 (CFO & Auditoría Causal)**: `deepseek-flash` (ventana plana 1M; Anthropic Claude retirado).
  - **Gobernanza**: RAG relacional aislado por `restaurant_id`, Prompt Caching XML (`AI_STATIC_RULES_VERSION`), `SAFE_INPUT_CEILING_TOKENS = 20_000` y `MONTHLY_BUDGET_EUR = 1.00 €/mes/local`.
- **Open Banking (`/backend/finance/services/banking/`)**: Patrón `BankProviderAdapter` con **GoCardless Bank Account Data (ex-Nordigen)** como proveedor primario PSD2 en España, **Importador Norma 43 (Cuaderno 43 AEB)** como fallback Zero-SCA para cuentas mancomunadas, y **Plaid** como proveedor secundario.
- **Pagos / MoR (Lemon Squeezy)**: Webhook firmado con HMAC-SHA256 en `/api/v1/auth/webhooks/lemon-squeezy/`.
- **Seguridad & Compliance**: Pillow, CORS Headers, SimpleJWT, cifrado AES-256 fail-closed, registros `append-only`, huella `file_sha256`, borrado lógico (`is_removed=True`) y deslinde expreso Anti-HERMES (pre-auditoría preventiva AEAT; no es un SIF emisor Veri\*Factu).

### App PWA Core (`/frontend` — `:3000`)

- **Framework**: Next.js 16.1.3 (App Router) + Next-PWA
- **UI/UX**: React 19.2.3, Tailwind CSS 4 ("Premium Dark": `#09090B`, `#7C3AED`, `#00FF66`, `#EF4444`), Framer Motion
- **Estado/Datos**: Zustand, React Hook Form, Zod
- **Visualización**: Recharts
- **Alcance**: `1 Usuario = 1 Local (1 CIF) = 1 WhatsApp`

### Landing SEO + Simulador Demo Unificado (`/frontend-sandbox` — `:3001`)

- **Framework**: Next.js 16.1.3 (App Router, Exportación Estática)
- **UI/UX**: React 19.2.3, Tailwind CSS 4, componentes Premium Dark, consentimientos GDPR integrados, Soft Gate por WhatsApp en `/demo`
- **Estado/Datos**: Zustand (Guardián de rutas `/demo` e hidratación)
- **Despliegue**: Exportación estática Next.js (`output: 'export'` -> directorio `/out` para hosting estático)

### Panel God Mode CEO (`/frontend-admin` — `:3002`)

- **Framework**: Next.js 16.1.6 (App Router)
- **UI/UX**: React 19.2.3, Tailwind CSS 4, Lucide React
- **Comunicaciones**: Axios
- **Visualización**: Recharts

---

## 5. Notas de Mantenimiento

- Mantener siempre sincronizadas las versiones de React y los tokens visuales "Premium Dark" entre los 3 módulos Next.js (`/frontend`, `/frontend-sandbox`, `/frontend-admin`).
- Toda modificación de arquitectura o stack debe validarse previamente contra `agentes/simbionte_master_plan.md`.
