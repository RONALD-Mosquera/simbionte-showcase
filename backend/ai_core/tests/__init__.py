"""
Suite de tests del motor IA (Ticket 2.1 corregido).

Los tests de ``ai_core/tests.py`` cubren las heurísticas financieras y las vistas.
Este paquete cubre la infraestructura de IA introducida por el Ticket 2.1:

  test_token_budget.py             → presupuesto y política de recorte
  test_rag_tenant_isolation.py     → aislamiento entre tenants (BLOQUEANTE)
  test_caching_policies.py         → caché automática (DeepSeek) vs explícita (Gemini)
  test_prompt_ordering_telemetry.py → orden de prefijos y telemetría de coste
  test_router_integration.py       → router, OCR y agente CFO
"""
