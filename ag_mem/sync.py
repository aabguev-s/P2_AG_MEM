"""Orquesta la actualización de la base: Instagram → publicaciones + imágenes + métricas."""
import json
from datetime import datetime, timedelta, timezone

from . import db as bd
from .errors import IGError
from .imagenes import guardar_imagen
from .instagram_client import elegir_imagen


def sincronizar(cliente, db, dias=30, max_media=200, execution_id=None, descargar_imagenes=True):
    """Actualiza publicaciones (hasta max_media) y métricas (las de los últimos `dias`)."""
    cliente.on_call = lambda ep, st, ms, err: bd.registrar_llamada(db, execution_id, ep, st, ms, err)
    limite = datetime.now(timezone.utc) - timedelta(days=dias)
    res = {"publicaciones": 0, "con_metricas": 0, "sin_metricas": 0,
           "imagenes_guardadas": 0, "sin_imagen": 0, "errores": []}
    for i, m in enumerate(cliente.iter_media()):
        if i >= max_media:
            break
        url_img = elegir_imagen(m)
        local = bd.imagen_local_existente(db, m["id"])
        if url_img and descargar_imagenes and not local:
            local = guardar_imagen(m["id"], url_img, http=cliente.http)
            if local:
                res["imagenes_guardadas"] += 1
        if not url_img:
            res["sin_imagen"] += 1
        bd.upsert_sincronizada(db, {
            "media_id": m["id"], "fecha": m["timestamp"],
            "formato": m.get("media_product_type") or m.get("media_type"),
            "caption": m.get("caption"),
            "hashtags": json.dumps(bd.extraer_hashtags(m.get("caption"))),
            "enlace": m.get("permalink"), "imagen_url": url_img, "imagen_local": local,
            "ultima_sync": bd.ahora()})
        res["publicaciones"] += 1
        if datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z") < limite:
            continue
        try:
            met = cliente.media_insights(m["id"])
        except IGError as e:
            res["errores"].append({"media_id": m["id"], **e.to_contract()})
            continue
        if not met:
            res["sin_metricas"] += 1            # → "sin evidencia suficiente", no 0
            continue
        bd.guardar_metricas(db, m["id"], met)
        res["con_metricas"] += 1
    db.commit()
    res["data_sources"] = [{"source": "instagram_graph_api",
                            "ref": f"{cliente.ig_user_id}/media + /insights"}]
    return res


def registrar_publicacion(db, execution_id, media_id, enlace=None, caption=None, formato=None,
                          fecha=None, asset_url=None, tema=None, hashtags=None,
                          descargar_imagen=True, http=None):
    """Registro post-publicación del contrato (AG-PUB → Orquestador → AG-MEM).
    asset_url es la imagen que se publicó; se guarda para que el registro tenga imagen
    aunque la sincronización aún no haya corrido."""
    local = None
    if asset_url and descargar_imagen:
        kwargs = {"http": http} if http else {}
        local = guardar_imagen(media_id, asset_url, **kwargs)
    tags_extraidos = set(bd.extraer_hashtags(caption))
    if hashtags:
        for h in hashtags:
            limpio = str(h).strip().lower()
            if limpio:
                tags_extraidos.add(limpio if limpio.startswith("#") else f"#{limpio}")
    hashtags_finales = sorted(tags_extraidos)
    fecha_final = fecha or bd.ahora()
    bd.upsert_contrato(db, {
        "media_id": media_id,
        "execution_id": execution_id,
        "fecha": fecha_final,
        "tema": tema,
        "formato": formato,
        "caption": caption,
        "hashtags": json.dumps(hashtags_finales, ensure_ascii=False),
        "enlace": enlace,
        "imagen_url": asset_url,
        "imagen_local": local,
        "ultima_sync": bd.ahora(),
    })
    db.commit()
    return {
        "registro_confirmado": True,
        "media_id": media_id,
        "execution_id": execution_id,
        "permalink": enlace,
        "fecha": fecha_final,
        "formato": formato,
        "tema": tema,
        "hashtags": hashtags_finales,
        "imagen_local": local,
    }
