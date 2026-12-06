# Contrato de Endpoints de AG-MEM para el Orquestador (AG-ORQ)

Documentación de integración para **AG-MEM (Paso 2 — Memoria Histórica y Desempeño)**, 100% alineada con la **Guía de Integración de `AG-ORQ`**.

---

## 1. Registro en Supabase (`orq.agentes`)

> [!NOTE]
> En el repositorio actual de `AG-ORQ` (`Retail-Content-Factory`, archivo `AG-ORQ-Main.json`), la tabla consultada en Supabase es **`orq.agentes`** (no `orq.registro_agentes`).

```sql
INSERT INTO orq.agentes (
  agent_id, nombre, equipo, orden_paso,
  endpoint_invoke, endpoint_health,
  version, contract_version, estado, timeout_ms, max_reintentos
) VALUES (
  'AG-MEM', 'Memoria Editorial y Desempeño', 'AG-MEM', 2,
  'https://<host>/v1/memory/analyze',
  'https://<host>/health',
  '1.0.0', '1.0', 'activo', 30000, 2
);
```

- **Cabecera requerida en `POST`:** `Content-Type: application/json`
- **SLA:** `< 30 000 ms` (timeout interno del LLM configurado en `22 s` por defecto).
- **Arranque local del servidor:**
  ```bash
  python -m ag_mem serve --host 0.0.0.0 --port 8000
  # o directamente con Uvicorn:
  uvicorn ag_mem.api:app --host 0.0.0.0 --port 8000
  ```

---

## 2. `POST /v1/memory/analyze` (`endpoint_invoke`)

Ejecuta el **Paso 2** del pipeline oficial. Lee únicamente el historial local de SQLite (sin sincronizar Instagram en línea para garantizar el SLA `< 30 000 ms`), ejecuta el análisis multimodal con Gemini y aplica validación determinística anti-alucinación.

### Solicitud (JSON enviado por `AG-ORQ`)
```json
{
  "execution_id": "EXE-0001",
  "business_profile_id": "BP-001",
  "iteration": 1,
  "parsed_request": {
    "intent": "promocionar",
    "topic_or_item": "20% de descuento",
    "period": "este fin de semana",
    "preferred_format": null,
    "business_profile_id": "BP-001"
  },
  "contexto_previo": {
    "AG-CTX": {
      "status": "ok",
      "agent_id": "AG-CTX",
      "data": { "...salida completa del paso 1..." }
    }
  },
  "correction_payload": null
}
```

- `AG-MEM` lee el contexto de negocio desde `contexto_previo["AG-CTX"]` y el detalle de la solicitud desde `parsed_request`.

### Respuesta Exitosa (`HTTP 200 OK`)
```json
{
  "status": "ok",
  "agent_id": "AG-MEM",
  "data": {
    "execution_id": "EXE-0001",
    "estado_evidencia": "suficiente",
    "total_publicaciones_analizadas": 5,
    "resumen_editorial": "Se publicaron 5 piezas recientes alternando FEED y REELS...",
    "historial_relevante": [
      {
        "media_id": "18151573414565281",
        "fecha": "2026-11-28T14:00:00+0000",
        "tema": "Lanzamiento de producto",
        "formato": "REELS",
        "resumen_contenido": "Video corto mostrando el servicio en uso.",
        "hashtags": ["#marca", "#novedad"],
        "metricas_resumen": "reach=1250, total_interactions=94"
      }
    ],
    "temas_a_evitar": [
      {
        "tema": "Promociones directas",
        "motivo": "Publicado en 3 de las últimas 5 piezas.",
        "evidencia_media_ids": ["18151573414565281"]
      }
    ],
    "hashtags_saturados": ["#oferta"],
    "recomendaciones": [
      {
        "recomendacion": "Priorizar formato REELS con enfoque educativo.",
        "tipo": "formato",
        "evidencia": {
          "num_publicaciones": 5,
          "metrica_usada": "reach",
          "media_ids_referencia": ["18151573414565281"],
          "detalle": "Los REELS obtuvieron mayor alcance promedio."
        }
      }
    ],
    "data_sources": [
      { "source": "agmem.publicaciones", "ref": "18151573414565281,..." },
      { "source": "agmem.metricas", "ref": "18151573414565281,..." },
      { "source": "llm.gemini", "ref": "gemini-2.5-flash (images=3)" }
    ],
    "warnings": [],
    "started_at": "2026-12-06T20:00:01+00:00",
    "finished_at": "2026-12-06T20:00:06+00:00"
  }
}
```

> [!NOTE]
> Si la cuenta aún no tiene publicaciones registradas en SQLite (`0` posts), `AG-MEM` responde de inmediato `HTTP 200 OK` con `"status": "ok"` y `"estado_evidencia": "sin evidencia suficiente"` sin invocar al LLM.

### Respuesta de Error Controlado
```json
{
  "status": "error",
  "message": "[TIMEOUT] Gemini no respondió a tiempo"
}
```

| Código HTTP | Escenario |
|---|---|
| `400` / `422` | Payload inválido o falta `execution_id` / configuración requerida. |
| `500` | Error interno controlado del especialista o fallo de API externa. |
| `504` | Tiempo de espera agotado llamando al modelo de IA (`AGMEM_LLM_TIMEOUT`, default `22 s`). |

---

## 3. `GET /health` (`endpoint_health`)

Verifica que `AG-MEM` esté operativo y que la base de datos SQLite responda correctamente.

### Respuesta Operativa (`HTTP 200 OK`)
```json
{
  "status": "ok",
  "agent_id": "AG-MEM",
  "database": "ok",
  "gemini_configured": true
}
```

### Respuesta No Disponible (`HTTP 503 Service Unavailable`)
```json
{
  "status": "error",
  "message": "Base de datos no disponible: ..."
}
```
