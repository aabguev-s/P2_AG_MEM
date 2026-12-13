"""Línea de comandos:  python -m ag_mem <comando>"""
import argparse
import json
import sys

from .config import API_HOST, API_PORT, DEFAULT_POST_LIMIT
from .db import abrir_db
from .errors import IGError
from .instagram_client import InstagramClient
from .pipeline import analizar_memoria_editorial
from .queries import publicaciones_recientes
from .sync import sincronizar


def _imprimir(obj):
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def main(argv=None):
    p = argparse.ArgumentParser(prog="ag_mem")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("accounts", help="cuentas visibles para el token")
    sub.add_parser("check", help="verifica token + cuenta")
    s = sub.add_parser("sync", help="actualiza publicaciones, imágenes y métricas")
    s.add_argument("--dias", type=int, default=30)
    s.add_argument("--sin-descarga", action="store_true", help="no guardar imágenes en disco")
    i = sub.add_parser("insights", help="métricas de una publicación")
    i.add_argument("media_id")
    l = sub.add_parser("listar", help="publicaciones guardadas, con imagen y métricas")
    l.add_argument("--n", type=int, default=10)
    an = sub.add_parser("analizar", help="analiza las últimas N publicaciones con IA y genera salida para AG-ORQ")
    an.add_argument("--n", type=int, default=DEFAULT_POST_LIMIT, help="cantidad de publicaciones recientes (default: 5)")
    an.add_argument("--execution-id", default="EXE-LOCAL", help="execution_id del Orquestador")
    an.add_argument("--business-profile-id", default=None, help="business_profile_id del cliente")
    an.add_argument("--request", dest="user_request", default=None, help="solicitud del usuario (dato de contexto)")
    an.add_argument("--sync", action="store_true", help="sincronizar con Instagram antes de analizar")
    an.add_argument("--dias", type=int, default=30, help="días de insights si se usa --sync")
    an.add_argument("--sin-imagenes", action="store_true", help="no adjuntar imágenes locales al modelo de IA")
    sv = sub.add_parser("serve", help="inicia el servidor HTTP FastAPI para AG-ORQ")
    sv.add_argument("--host", default=API_HOST, help=f"host de escucha (default: {API_HOST})")
    sv.add_argument("--port", type=int, default=API_PORT, help=f"puerto de escucha (default: {API_PORT})")
    a = p.parse_args(argv)
    try:
        if a.cmd == "serve":
            import uvicorn
            uvicorn.run("ag_mem.api:app", host=a.host, port=a.port)
            return
        if a.cmd == "listar":                       # solo lee la base, no necesita token
            _imprimir(publicaciones_recientes(abrir_db(), a.n))
            return
        if a.cmd == "analizar":
            res = analizar_memoria_editorial(
                abrir_db(),
                execution_id=a.execution_id,
                business_profile_id=a.business_profile_id,
                user_request=a.user_request,
                limite=a.n,
                sincronizar_antes=a.sync,
                dias_sync=a.dias,
                incluir_imagenes=not a.sin_imagenes,
            )
            _imprimir(res)
            if res.get("status") in ("error", "failed"):
                sys.exit(1)
            return
        c = InstagramClient()
        if a.cmd == "accounts":
            _imprimir(c.cuentas_asignadas())
        elif a.cmd == "check":
            _imprimir(c.cuenta())
        elif a.cmd == "insights":
            _imprimir(c.media_insights(a.media_id))
        elif a.cmd == "sync":
            _imprimir(sincronizar(c, abrir_db(), dias=a.dias,
                                  descargar_imagenes=not a.sin_descarga))
    except IGError as e:
        print(json.dumps({"error": e.to_contract()}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
    except KeyError as e:
        print(f"Falta la variable de entorno {e}", file=sys.stderr)
        sys.exit(2)
