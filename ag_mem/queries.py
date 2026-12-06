"""Lectura de la base: publicaciones SIEMPRE con su imagen y su última métrica."""
import json

_SQL = """
SELECT p.*, m.capturado, m.reach, m.views, m.likes, m.comments, m.saved, m.shares,
       m.total_interactions
FROM publicaciones p
LEFT JOIN metricas m ON m.media_id = p.media_id
  AND m.capturado = (SELECT MAX(capturado) FROM metricas WHERE media_id = p.media_id)
{where}
ORDER BY p.fecha DESC
{limit}
"""
_METRICAS = ("reach", "views", "likes", "comments", "saved", "shares", "total_interactions")


def _fila_a_dict(f):
    met = {k: f[k] for k in _METRICAS if f[k] is not None}
    return {
        "media_id": f["media_id"], "execution_id": f["execution_id"], "origen": f["origen"],
        "fecha": f["fecha"], "tema": f["tema"], "formato": f["formato"], "caption": f["caption"],
        "hashtags": json.loads(f["hashtags"] or "[]"), "enlace": f["enlace"],
        "imagen": {"url": f["imagen_url"], "local": f["imagen_local"]},
        "metricas": ({"capturado": f["capturado"], **met} if met else None),  # None = sin evidencia
    }


def publicaciones_recientes(db, limite=10):
    filas = db.execute(_SQL.format(where="", limit="LIMIT ?"), (limite,)).fetchall()
    return [_fila_a_dict(f) for f in filas]


def publicacion(db, media_id):
    f = db.execute(_SQL.format(where="WHERE p.media_id = ?", limit=""), (media_id,)).fetchone()
    return _fila_a_dict(f) if f else None
