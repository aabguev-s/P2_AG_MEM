"""Base de datos propia de AG-MEM (SQLite). Esquema y escrituras básicas."""
import json
import re
import sqlite3
from datetime import datetime, timezone

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS publicaciones (
  media_id     TEXT PRIMARY KEY,
  execution_id TEXT,
  origen       TEXT NOT NULL,          -- 'contrato' | 'sincronizado'
  fecha        TEXT NOT NULL,
  tema         TEXT,                   -- lo completa la lógica/LLM de AG-MEM
  formato      TEXT,
  caption      TEXT,
  hashtags     TEXT,                   -- JSON
  enlace       TEXT,
  imagen_url   TEXT,                   -- URL vigente (puede caducar)
  imagen_local TEXT,                   -- copia guardada en disco
  ultima_sync  TEXT
);
CREATE TABLE IF NOT EXISTS metricas (
  media_id  TEXT NOT NULL REFERENCES publicaciones(media_id),
  capturado TEXT NOT NULL,
  reach INTEGER, views INTEGER, likes INTEGER, comments INTEGER,
  saved INTEGER, shares INTEGER, total_interactions INTEGER,
  PRIMARY KEY (media_id, capturado)
);
CREATE TABLE IF NOT EXISTS sync_log (   -- trazabilidad de cada llamada a la API
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT, execution_id TEXT, endpoint TEXT, http_status INTEGER, ms INTEGER, error TEXT
);
CREATE TABLE IF NOT EXISTS ejecuciones_log (  -- trazabilidad obligatoria de AG-MEM (Sección 8)
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  execution_id TEXT NOT NULL,
  iteration INTEGER NOT NULL DEFAULT 1,
  business_profile_id TEXT,
  user_request TEXT,
  input_recibido TEXT,
  fuentes_consultadas TEXT,
  output_generado TEXT,
  inicio TEXT NOT NULL,
  fin TEXT NOT NULL,
  agente_siguiente TEXT,
  estado TEXT NOT NULL,
  error TEXT
);
"""

_HASHTAG_RE = re.compile(r"#\w+", re.UNICODE)


def ahora():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def extraer_hashtags(caption):
    return sorted({h.lower() for h in _HASHTAG_RE.findall(caption or "")})


def abrir_db(ruta=None):
    target = ruta or DB_PATH
    db = sqlite3.connect(target, timeout=10.0, check_same_thread=False)
    db.row_factory = sqlite3.Row
    if target != ":memory:":
        db.execute("PRAGMA journal_mode=WAL;")
    db.executescript(SCHEMA)
    existentes = {r["name"] for r in db.execute("PRAGMA table_info(publicaciones)")}
    for col in ("imagen_url", "imagen_local"):            # migración si la tabla es de una versión anterior
        if col not in existentes:
            db.execute(f"ALTER TABLE publicaciones ADD COLUMN {col} TEXT")
    return db


def registrar_llamada(db, execution_id, endpoint, status, ms, error):
    db.execute("INSERT INTO sync_log(ts, execution_id, endpoint, http_status, ms, error) "
               "VALUES(?,?,?,?,?,?)",
               (ahora(), execution_id, endpoint, status, ms,
                json.dumps(error) if error else None))


def upsert_sincronizada(db, d):
    """Publicación descubierta por la API. No pisa execution_id ni origen='contrato'."""
    db.execute(
        """INSERT INTO publicaciones(media_id, origen, fecha, formato, caption, hashtags, enlace,
                                     imagen_url, imagen_local, ultima_sync)
           VALUES(:media_id,'sincronizado',:fecha,:formato,:caption,:hashtags,:enlace,
                  :imagen_url,:imagen_local,:ultima_sync)
           ON CONFLICT(media_id) DO UPDATE SET
             fecha=excluded.fecha, formato=excluded.formato, caption=excluded.caption,
             hashtags=excluded.hashtags, enlace=excluded.enlace,
             imagen_url=COALESCE(excluded.imagen_url, publicaciones.imagen_url),
             imagen_local=COALESCE(excluded.imagen_local, publicaciones.imagen_local),
             ultima_sync=excluded.ultima_sync""", d)


def upsert_contrato(db, d):
    """Registro que llega por el contrato (vía Orquestador). Vincula execution_id."""
    params = {"tema": None, **d}
    db.execute(
        """INSERT INTO publicaciones(media_id, execution_id, origen, fecha, tema, formato, caption,
                                     hashtags, enlace, imagen_url, imagen_local, ultima_sync)
           VALUES(:media_id,:execution_id,'contrato',:fecha,:tema,:formato,:caption,:hashtags,:enlace,
                  :imagen_url,:imagen_local,:ultima_sync)
           ON CONFLICT(media_id) DO UPDATE SET
             execution_id=excluded.execution_id,
             origen='contrato',
             tema=COALESCE(excluded.tema, publicaciones.tema),
             formato=COALESCE(excluded.formato, publicaciones.formato),
             caption=COALESCE(excluded.caption, publicaciones.caption),
             hashtags=COALESCE(excluded.hashtags, publicaciones.hashtags),
             enlace=COALESCE(excluded.enlace, publicaciones.enlace),
             imagen_url=COALESCE(excluded.imagen_url, publicaciones.imagen_url),
             imagen_local=COALESCE(excluded.imagen_local, publicaciones.imagen_local),
             ultima_sync=excluded.ultima_sync""", params)


def guardar_metricas(db, media_id, met):
    db.execute(
        """INSERT OR REPLACE INTO metricas(media_id, capturado, reach, views, likes, comments,
                                           saved, shares, total_interactions)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (media_id, ahora(), met.get("reach"), met.get("views"), met.get("likes"),
         met.get("comments"), met.get("saved"), met.get("shares"), met.get("total_interactions")))


def imagen_local_existente(db, media_id):
    import os
    fila = db.execute("SELECT imagen_local FROM publicaciones WHERE media_id=?", (media_id,)).fetchone()
    return fila["imagen_local"] if fila and fila["imagen_local"] and os.path.exists(fila["imagen_local"]) else None


def actualizar_temas(db, temas_por_media_id):
    """Guarda en publicaciones.tema el tema inferido por el agente de IA."""
    for media_id, tema in temas_por_media_id.items():
        if media_id and tema:
            db.execute("UPDATE publicaciones SET tema=? WHERE media_id=?", (tema, media_id))


def registrar_ejecucion(
    db,
    *,
    execution_id,
    iteration=1,
    business_profile_id=None,
    user_request=None,
    input_recibido=None,
    fuentes_consultadas=None,
    output_generado=None,
    inicio,
    fin,
    agente_siguiente=None,
    estado,
    error=None,
):
    """Persiste la traza completa de una ejecución de AG-MEM (Sección 8 del contrato)."""
    db.execute(
        """INSERT INTO ejecuciones_log(
             execution_id, iteration, business_profile_id, user_request,
             input_recibido, fuentes_consultadas, output_generado,
             inicio, fin, agente_siguiente, estado, error)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            execution_id,
            iteration,
            business_profile_id,
            user_request,
            json.dumps(input_recibido, ensure_ascii=False) if input_recibido is not None else None,
            json.dumps(fuentes_consultadas, ensure_ascii=False) if fuentes_consultadas is not None else None,
            json.dumps(output_generado, ensure_ascii=False) if output_generado is not None else None,
            inicio,
            fin,
            agente_siguiente,
            estado,
            json.dumps(error, ensure_ascii=False) if error is not None else None,
        ),
    )
