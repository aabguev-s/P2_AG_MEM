# AG-MEM — Agente de Memoria Editorial y Desempeño

**AG-MEM** es el agente especialista correspondiente al **Paso 2 (Memoria Histórica y Desempeño)** dentro del sistema multiagente de generación de contenido para Instagram coordinado por el Orquestador (**AG-ORQ**).

Su objetivo es mantener un historial local de publicaciones e insights de Instagram, analizar las publicaciones más recientes de forma multimodal (texto, hashtags, formato, métricas e imágenes) usando **Google Gemini**, y entregar un diagnóstico editorial estructurado y verificable para que **AG-EST** (Estratega de Contenido) decida qué publicar sin repetir temas ni saturar hashtags.

---

## ¿Cómo funciona el agente?

AG-MEM separa su operación en **dos fases independientes** para garantizar tiempos de respuesta rápidos y cumplir el **SLA `< 30 000 ms`** exigido por `AG-ORQ`:

### 1. Fase de sincronización (offline / programada)
Mediante la CLI (`python -m ag_mem sync`), el agente consulta la **Instagram Graph API** y persiste localmente:
- Metadatos de las publicaciones (`media_id`, fecha, formato, caption, hashtags, enlace) en la tabla `publicaciones` de SQLite (`agmem.db`).
- Copias locales de las imágenes/portadas en la carpeta `imagenes/` (`<media_id>.jpg`), ya que las URLs de Meta caducan.
- Snapshots de métricas (`reach`, `views`, `likes`, `comments`, `saved`, `shares`, `total_interactions`) en la tabla `metricas`.
- Trazabilidad de cada llamada HTTP a Meta en `sync_log`.

### 2. Fase de análisis en línea (`POST /v1/memory/analyze`)
Cuando `AG-ORQ` invoca al agente en el Paso 2 del pipeline:
1. **Validación de entrada**: Valida el JSON recibido contra el contrato oficial de `AG-ORQ` (soportando tanto las claves de la Guía de Integración como las de `ORQ-IA-Parser-Guardrail` y tolerando campos opcionales en `null`).
2. **Lectura local (sin llamar a Instagram)**: Recupera de SQLite únicamente las últimas `N` publicaciones (por defecto `5`) junto con su última métrica e imagen local.
3. **Cortocircuito sin historial (`0` publicaciones)**: Si aún no hay publicaciones en SQLite, responde inmediatamente `HTTP 200 OK` con `"estado_evidencia": "sin evidencia suficiente"` sin invocar al LLM.
4. **Análisis multimodal con Gemini**: Envía las publicaciones, sus imágenes locales, el contexto de negocio (`contexto_previo["AG-CTX"]`), la solicitud (`parsed_request` / `texto_original`) y, si existe en iteraciones de corrección, `correction_payload`. Utiliza **Structured Outputs** (`AnalisisEditorialLLM`) con un timeout interno de `22 s` por defecto.
5. **Validación determinística anti-alucinación**: Antes de devolver la respuesta, el código verifica determinísticamente la salida del modelo.
6. **Persistencia y trazabilidad**: Actualiza el campo `tema` inferido en `publicaciones`, registra la ejecución completa en `ejecuciones_log` y devuelve el JSON bajo el contrato `AG-ORQ` v1.0 listo para pasar a `AG-EST`.

```mermaid
flowchart LR
    IG["Instagram Graph API"] -->|"CLI sync (offline)"| DB[("SQLite agmem.db + imagenes/")]
    ORQ["AG-ORQ (Paso 2)"] -->|"POST /v1/memory/analyze"| API["FastAPI (ag_mem.api)"]
    API -->|"Lee últimas N publicaciones"| DB
    API -->|"Texto + métricas + imágenes"| LLM["Gemini (Structured Outputs)"]
    LLM --> VAL["Validador Anti-Alucinación"]
    VAL -->|"Actualiza temas + ejecuciones_log"| DB
    VAL -->|"HTTP 200 OK (Contrato v1.0)"| ORQ
```

---

## Controles de seguridad y anti-alucinación

AG-MEM aplica reglas estrictas tanto en el prompt como mediante validación determinística en Python (`validar_y_sanitizar_analisis`):

- **Cero `media_id` inventados**: Cualquier `media_id` devuelto por el LLM que no exista en los registros reales recuperados de SQLite se descarta automáticamente y se reporta en `warnings`.
- **Control de métricas faltantes**: Si una publicación tiene `metricas = null`, el campo `metricas_resumen` se fuerza a `"sin evidencia suficiente"`. Si ninguna publicación tiene métricas, se fuerza `estado_evidencia = "sin evidencia suficiente"` y no se concluye rendimiento por métricas.
- **Mínimo de publicaciones**: Si hay menos publicaciones que `AGMEM_MIN_POSTS` (por defecto `3`), `estado_evidencia` se marca obligatoriamente como `"sin evidencia suficiente"`.
- **Protección contra inyección de instrucciones**: Todo contenido proveniente de `texto_original`, `parsed_request`, `contexto_previo`, `correction_payload` y `caption` se trata estrictamente como **dato** y nunca como instrucción del sistema.
- **Diseño agnóstico de industria**: El agente no asume un rubro fijo; adapta el análisis únicamente al historial y perfil de negocio recibidos.
- **Protección de credenciales**: Los tokens de acceso se sanitizan (`limpiar_token`) antes de escribirse en logs o mensajes de error.

---

## Estructura del proyecto

```text
P2_AG_MEM/
├── ag_mem/
│   ├── __main__.py           # Punto de entrada: python -m ag_mem <comando>
│   ├── api.py                # Servidor FastAPI: GET /health y POST /v1/memory/analyze
│   ├── pipeline.py           # Flujo post-recuperación y punto de entrada para AG-ORQ
│   ├── ai_analyzer.py        # Cliente multimodal Gemini + validación anti-alucinación
│   ├── schemas.py            # Esquemas Pydantic v2 (salida IA y contrato AG-ORQ)
│   ├── db.py                 # Esquema SQLite, escrituras y auditoría (ejecuciones_log)
│   ├── queries.py            # Consultas de publicaciones con imagen y última métrica
│   ├── sync.py               # Sincronización con Instagram y registro post-publicación
│   ├── instagram_client.py   # Cliente HTTP para Instagram Graph API
│   ├── imagenes.py           # Descarga local de imágenes/portadas
│   ├── cli.py                # Comandos de línea de comandos
│   ├── config.py             # Carga de variables de entorno y parámetros globales
│   └── errors.py             # Errores estructurados (IGError) y sanitización de tokens
├── tests/
│   ├── test_api.py           # Pruebas de endpoints HTTP (FastAPI TestClient)
│   └── test_pipeline.py      # Pruebas unitarias de pipeline, anti-alucinación y multimodalidad
├── endpoints_orquestador.md  # Contrato detallado de integración con AG-ORQ y SQL de registro
├── ESTRUCTURA.md             # Resumen técnico de módulos y tablas
├── _.env.example             # Plantilla de variables de entorno
└── requirements.txt          # Dependencias Python
```

### Tablas de SQLite (`agmem.db`)

| Tabla | Propósito |
|---|---|
| `publicaciones` | Historial editorial (`media_id`, `execution_id`, `origen`, `fecha`, `tema`, `formato`, `caption`, `hashtags`, `enlace`, `imagen_url`, `imagen_local`). |
| `metricas` | Snapshots de desempeño por publicación (`reach`, `views`, `likes`, `comments`, `saved`, `shares`, `total_interactions`). |
| `sync_log` | Trazabilidad de cada llamada a la Instagram Graph API (endpoint, estado HTTP, latencia y error). |
| `ejecuciones_log` | Auditoría completa de cada ejecución invocada por `AG-ORQ` o CLI (entrada, fuentes consultadas, salida, tiempos y estado). |

---

## Instalación y configuración

### 1. Instalar dependencias
Requiere Python 3.10 o superior:

```bash
pip install -r requirements.txt
```

### 2. Configurar variables de entorno
Copia la plantilla `_.env.example` a `.env` y completa tus credenciales (nunca subas `.env` al repositorio):

```bash
cp _.env.example .env
```

| Variable | Requerida | Valor por defecto | Descripción |
|---|---|---|---|
| `GEMINI_API_KEY` | Sí (para análisis IA) | — | Clave de API de Google Gemini (también acepta `GOOGLE_API_KEY`). |
| `GEMINI_MODEL` | No | `gemini-2.5-flash` | Modelo de Gemini a utilizar para el análisis multimodal. |
| `IG_ACCESS_TOKEN` | Solo para CLI `sync`/`check` | — | Token de acceso de Meta / Instagram Graph API. |
| `IG_USER_ID` | Solo para CLI `sync`/`check` | — | ID de la cuenta profesional de Instagram. |
| `IG_GRAPH_VERSION` | No | `v25.0` | Versión de la Graph API de Meta. |
| `AGMEM_DB` | No | `agmem.db` | Ruta al archivo de base de datos SQLite. |
| `AGMEM_IMG_DIR` | No | `imagenes` | Directorio donde se guardan las imágenes locales. |
| `AGMEM_POST_LIMIT` | No | `5` | Número máximo de publicaciones recientes enviadas al análisis. |
| `AGMEM_MIN_POSTS` | No | `3` | Mínimo de publicaciones requerido para declarar evidencia suficiente. |
| `AGMEM_LLM_TIMEOUT` | No | `22` | Timeout en segundos para llamadas a Gemini (mantiene SLA `< 30 s`). |
| `AGMEM_HOST` | No | `0.0.0.0` | Host de escucha del servidor HTTP. |
| `AGMEM_PORT` | No | `8000` | Puerto de escucha del servidor HTTP. |

---

## Uso del servidor HTTP (Integración con `AG-ORQ`)

### Iniciar el servidor

```bash
python -m ag_mem serve --host 0.0.0.0 --port 8000
```

O directamente con Uvicorn:

```bash
uvicorn ag_mem.api:app --host 0.0.0.0 --port 8000
```

La documentación interactiva OpenAPI queda disponible en `http://localhost:8000/docs`.

### Endpoints disponibles

Para el contrato completo de campos y la sentencia SQL de registro en Supabase (`orq.agentes`), consulta [`endpoints_orquestador.md`](endpoints_orquestador.md).

#### 1. `GET /health`
Verifica que el servicio esté activo, que SQLite responda y si `GEMINI_API_KEY` está configurada.

```bash
curl http://localhost:8000/health
```

Respuesta (`200 OK`):
```json
{
  "status": "ok",
  "agent_id": "AG-MEM",
  "database": "ok",
  "gemini_configured": true
}
```

Si la base de datos no está disponible, devuelve `HTTP 503` con `{"status": "error", "message": "Base de datos no disponible: ..."}`.

#### 2. `POST /v1/memory/analyze`
Ejecuta el análisis editorial sobre las últimas publicaciones almacenadas en SQLite.

```bash
curl -X POST http://localhost:8000/v1/memory/analyze \
  -H "Content-Type: application/json" \
  -d '{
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
        "data": { "nombre": "Cuenta Demo" }
      }
    },
    "correction_payload": null
  }'
```

**Códigos de respuesta HTTP:**
- `200 OK`: Análisis completado (`{"status": "ok", "agent_id": "AG-MEM", "data": {...}}`).
- `400 Bad Request`: Error de configuración o entrada inválida controlada (`[INVALID_INPUT]`, p. ej. falta `GEMINI_API_KEY`).
- `422 Unprocessable Entity`: JSON inválido o falta `execution_id`.
- `500 Internal Server Error`: Error interno controlado o fallo del proveedor LLM.
- `504 Gateway Timeout`: Se superó `AGMEM_LLM_TIMEOUT` esperando respuesta de Gemini.

---

## Uso por línea de comandos (CLI)

Además del servidor HTTP, AG-MEM ofrece comandos de administración y sincronización local:

```bash
# Verificar cuentas visibles y credenciales de Instagram
python -m ag_mem accounts
python -m ag_mem check

# Sincronizar publicaciones, imágenes y métricas de los últimos 30 días
python -m ag_mem sync --dias 30

# Consultar métricas de una publicación específica
python -m ag_mem insights <MEDIA_ID>

# Listar publicaciones guardadas en SQLite con imagen y última métrica
python -m ag_mem listar --n 5

# Ejecutar un análisis editorial local desde la terminal
python -m ag_mem analizar --n 5 --execution-id EXE-LOCAL --request "Promoción de fin de semana"

# Iniciar servidor HTTP para AG-ORQ
python -m ag_mem serve --host 0.0.0.0 --port 8000
```

---

## Pruebas

Para ejecutar la suite completa de pruebas unitarias y de endpoints HTTP (no requiere conexión externa):

```bash
python -m unittest discover -s tests -v
```

Las pruebas cubren:
- Operatividad y fallo (`200` / `503`) de `GET /health`.
- Contrato completo de `POST /v1/memory/analyze` (tanto esquema de la Guía de Integración como payload real de `AG-ORQ-Main.json` / n8n).
- Manejo de base vacía (`0` posts sin invocar al LLM), campos opcionales en `null` y `correction_payload`.
- Códigos de error HTTP (`400`, `422`, `500`, `504`).
- Validación determinística anti-alucinación, persistencia de temas en SQLite, auditoría en `ejecuciones_log` y adjuntado multimodal de imágenes locales.
