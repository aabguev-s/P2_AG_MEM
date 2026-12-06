"""Cliente de la Graph API de Instagram (Unified Login). Solo hace peticiones; no toca la base."""
import os
import time

import requests

from .config import (GRAPH, VERSION, MEDIA_FIELDS, INSIGHT_METRICS, RETRYABLE_IG_CODES)
from .errors import IGError, limpiar_token


def elegir_imagen(m):
    """URL de la imagen de una publicación.
    Foto → media_url · Video/Reel → thumbnail_url · Carrusel → portada o primer hijo."""
    if m.get("media_type") == "VIDEO":
        return m.get("thumbnail_url") or m.get("media_url")
    url = m.get("media_url")
    if not url:
        for hijo in (m.get("children") or {}).get("data", []):
            url = hijo.get("media_url") or hijo.get("thumbnail_url")
            if url:
                break
    return url or m.get("thumbnail_url")


class InstagramClient:
    def __init__(self, token=None, ig_user_id=None, timeout=15, reintentos=2,
                 on_call=None, session=None):
        self.token = token or os.environ["IG_ACCESS_TOKEN"]
        self.ig_user_id = ig_user_id or os.getenv("IG_USER_ID")
        self.timeout, self.reintentos = timeout, reintentos
        self.on_call = on_call            # callback(endpoint, http_status, ms, error) → traza
        self.http = session or requests

    # ---------- núcleo ----------
    def _get(self, ruta, params=None):
        if ruta.startswith("http"):                       # URL de paginación (ya trae token)
            url, params = ruta, {}
        else:
            url = f"{GRAPH}/{VERSION}/{ruta.lstrip('/')}"
            params = {**(params or {}), "access_token": self.token}
        endpoint = limpiar_token(url.split("?")[0])
        ultimo = None
        for intento in range(self.reintentos + 1):
            t0, status = time.time(), None
            try:
                r = self.http.get(url, params=params, timeout=self.timeout)
                status = r.status_code
                cuerpo = r.json() if r.content else {}
                if status == 200 and "error" not in cuerpo:
                    self._log(endpoint, status, t0, None)
                    return cuerpo
                ultimo = self._mapear_error(status, cuerpo.get("error", {}))
            except requests.Timeout:
                ultimo = IGError("TIMEOUT", "Instagram no respondió a tiempo", True)
            except requests.RequestException as e:
                ultimo = IGError("EXTERNAL_API_ERROR", limpiar_token(e), True)
            except ValueError:
                ultimo = IGError("EXTERNAL_API_ERROR", "Respuesta no es JSON válido", True)
            self._log(endpoint, status, t0, ultimo)
            if not ultimo.retryable or intento == self.reintentos:
                raise ultimo
            time.sleep(2 ** intento)
        raise ultimo

    @staticmethod
    def _mapear_error(status, err):
        ig_code, msg = err.get("code"), err.get("message", "Error de la API de Instagram")
        if ig_code == 190:
            return IGError("EXTERNAL_API_ERROR", "Token inválido o vencido: " + msg, False, ig_code)
        if ig_code == 100:                                # parámetro o métrica no soportada
            return IGError("INVALID_INPUT", msg, False, ig_code)
        if ig_code in RETRYABLE_IG_CODES or (status or 0) >= 500 or status == 429:
            return IGError("EXTERNAL_API_ERROR", msg, True, ig_code)
        return IGError("EXTERNAL_API_ERROR", msg, False, ig_code)

    def _log(self, endpoint, status, t0, error):
        if self.on_call:
            self.on_call(endpoint, status, int((time.time() - t0) * 1000),
                         error.to_contract() if error else None)

    # ---------- consultas ----------
    def cuentas_asignadas(self):
        """Cuentas de Instagram a las que tiene acceso el token."""
        return self._get("me/assigned_instagram_accounts", {"fields": "id,username"}).get("data", [])

    def cuenta(self):
        return self._get(self.ig_user_id, {"fields": "id,username,media_count,followers_count"})

    def iter_media(self, limite_pagina=50):
        """Publicaciones (con campos de imagen), de la más nueva a la más antigua."""
        page = self._get(f"{self.ig_user_id}/media",
                         {"fields": MEDIA_FIELDS, "limit": limite_pagina})
        while True:
            yield from page.get("data", [])
            siguiente = page.get("paging", {}).get("next")
            if not siguiente:
                return
            page = self._get(siguiente)

    @staticmethod
    def _parsear_insights(cuerpo):
        out = {}
        for item in cuerpo.get("data", []):
            valores = item.get("values") or []
            valor = valores[0].get("value") if valores else item.get("total_value", {}).get("value")
            if isinstance(valor, (int, float)):
                out[item["name"]] = valor
        return out

    def media_insights(self, media_id, metricas=INSIGHT_METRICS):
        """Métricas de una publicación. {} si no hay datos (no es lo mismo que 0).
        Si una métrica no aplica a ese formato, las pide una por una y omite las rechazadas."""
        try:
            return self._parsear_insights(
                self._get(f"{media_id}/insights", {"metric": ",".join(metricas)}))
        except IGError as e:
            if e.ig_code != 100:
                raise
        out = {}
        for m in metricas:
            try:
                out.update(self._parsear_insights(self._get(f"{media_id}/insights", {"metric": m})))
            except IGError as e:
                if e.ig_code != 100:
                    raise
        return out

    def cuenta_insights(self, metricas=("reach", "views"), periodo="day", desde=None, hasta=None):
        """Métricas de cuenta (opcional). desde/hasta en timestamp UNIX."""
        params = {"metric": ",".join(metricas), "period": periodo, "metric_type": "total_value"}
        if desde:
            params["since"] = desde
        if hasta:
            params["until"] = hasta
        return self._parsear_insights(self._get(f"{self.ig_user_id}/insights", params))
