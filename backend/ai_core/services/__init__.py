"""
ai_core/services/__init__.py
-----------------------------
Paquete de servicios del motor analítico y de IA.

NOTA: este fichero faltaba. El paquete funcionaba por *namespace packages* de
Python 3.3+, que es frágil (rompe herramientas de empaquetado y algunos
analizadores estáticos). Se añade explícitamente.

MAPA DE MÓDULOS
---------------
  ai_cfo.py            → Heurísticas financieras y deduplicación (sin LLM)
  metrics_service.py   → Cálculo de KPIs del dashboard
  llm_agent.py         → Agente CFO conversacional (consume el router)
  llm_router.py        → Enrutador híbrido Gemini (OCR) / DeepSeek (razonamiento)
  llm_client.py        → Cliente HTTP de proveedores
  prompt_builder.py    → Composición del prompt (orden de prefijos cacheables)
  rag_service.py       → Recuperación de contexto por tenant
  caching_service.py   → Políticas de caché por proveedor
  token_engine.py      → Conteo de tokens y tarifario
  token_budget.py      → Presupuesto de tokens por llamada
  telemetry.py         → Persistencia de consumo IA (Unit Economics)
"""
