"""Descarga y guarda la imagen de cada publicación.
Las URLs del CDN de Instagram caducan; la copia local es la que dura."""
import os
import re

import requests

from .config import IMG_DIR

_EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}


def guardar_imagen(media_id, url, carpeta=IMG_DIR, http=requests, timeout=20):
    """Devuelve la ruta local o None si falla (un fallo de imagen no debe romper la sincronización).
    No envía el token: el CDN no lo necesita."""
    try:
        r = http.get(url, timeout=timeout)
        tipo = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if r.status_code != 200 or tipo not in _EXT or not r.content:
            return None
        os.makedirs(carpeta, exist_ok=True)
        nombre = re.sub(r"[^\w-]", "_", str(media_id)) + _EXT[tipo]
        ruta = os.path.join(carpeta, nombre)
        with open(ruta, "wb") as f:
            f.write(r.content)
        return ruta
    except (requests.RequestException, OSError):
        return None
