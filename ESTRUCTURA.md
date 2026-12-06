# AG-MEM · Estructura del proyecto

```
agmem_proyecto/
├── ag_mem/
│   ├── __main__.py           # permite:  python -m ag_mem <comando>
│   ├── cli.py                # comandos: accounts · check · sync · insights · listar · analizar
│   ├── config.py             # variables de entorno, versión de API, campos, métricas y Gemini
│   ├── errors.py             # IGError (forma del contrato) + limpiar_token
│   ├── instagram_client.py   # peticiones a la Graph API (solo red, no toca la base)
│   ├── imagenes.py           # descarga y guarda la imagen de cada publicación
│   ├── db.py                 # esquema SQLite, escrituras y trazabilidad (ejecuciones_log)
│   ├── sync.py               # sincronizar() y registrar_publicacion()
│   ├── queries.py            # lectura: publicaciones con imagen + última métrica
│   ├── schemas.py            # esquemas Pydantic v2 (salida IA + Contrato v1.0 Orquestador)
│   ├── ai_analyzer.py        # cliente multimodal Gemini (Structured Outputs + anti-alucinación)
│   └── pipeline.py           # flujo post-recuperación: últimos 5 posts → IA → Contrato v1.0
├── imagenes/                 # (se crea sola) copias locales: <media_id>.jpg
├── agmem.db                  # (se crea sola) base SQLite
├── .env.example              # copiar a .env y completar (no subir .env)
├── .gitignore
├── requirements.txt
└── ESTRUCTURA.md
```

## Quién llama a quién

```
cli.py ──► sync.py ──► instagram_client.py ──► Graph API (Meta)
              │                │
              │                └─ elegir_imagen() → URL de la imagen
              ├──► imagenes.py ──► disco (imagenes/)
              └──► db.py ──► agmem.db
                     ▲
cli.py (listar) ──► queries.py
```

## Flujo de datos

```
Instagram ──/media (+media_url)──► publicaciones (imagen_url, imagen_local)
Instagram ──/{id}/insights───────► metricas (snapshots con fecha)
AG-PUB ► Orquestador ► registrar_publicacion() ► publicaciones (execution_id, origen='contrato')
Cada llamada a la API ───────────► sync_log (trazabilidad)
```

## Tablas

| Tabla | Para qué |
|---|---|
| `publicaciones` | historial: fecha, formato, caption, hashtags, enlace, **imagen_url**, **imagen_local** |
| `metricas` | snapshots por publicación (reach, views, likes, comments, saved, shares) |
| `sync_log` | endpoint, estado HTTP, milisegundos y error de cada llamada |

## Ejecución (desde la carpeta `agmem_proyecto/`)

```bash
pip install -r requirements.txt
cp .env.example .env              # completa IG_ACCESS_TOKEN e IG_USER_ID
python -m ag_mem accounts
python -m ag_mem check
python -m ag_mem sync --dias 30
python -m ag_mem listar --n 5     # publicaciones con imagen y métricas
```
