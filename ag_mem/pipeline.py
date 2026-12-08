"""Flujo post-recuperación de AG-MEM: últimas N publicaciones → Agente IA → Contrato AG-ORQ."""
from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from . import db as bd
from .ai_analyzer import GeminiEditorialAnalyzer, validar_y_sanitizar_analisis
from .config import (
    AGENT_ID,
    DEFAULT_POST_LIMIT,
    MIN_POSTS_FOR_RECOMMENDATIONS,
    NEXT_AGENT_ID,
)
from .errors import IGError, limpiar_token
from .queries import publicaciones_recientes
from .schemas import (
    DataSource,
    OrchestratorErrorResponse,
    OrchestratorRequest,
    OrchestratorSuccessResponse,
)
from .sync import sincronizar


def _construir_data_sources(
    posts: list[dict[str, Any]],
    sync_sources: list[dict[str, str]] | None = None,
    llm_meta: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    sources: list[DataSource] = []
    if sync_sources:
        for s in sync_sources:
            sources.append(DataSource(source=s["source"], ref=s["ref"]))

    media_ids = [str(p["media_id"]) for p in posts if p.get("media_id")]
    sources.append(
        DataSource(
            source="agmem.publicaciones",
            ref=(",".join(media_ids) if media_ids else "sin_registros"),
        )
    )

    con_metricas = [str(p["media_id"]) for p in posts if p.get("metricas")]
    if con_metricas:
        sources.append(
            DataSource(source="agmem.metricas", ref=",".join(con_metricas))
        )

    if llm_meta and llm_meta.get("model"):
        sources.append(
            DataSource(
                source="llm.gemini",
                ref=f"{llm_meta['model']} (images={llm_meta.get('images_attached', 0)})",
            )
        )
    return [s.model_dump() for s in sources]


def _resumir_parsed_request(parsed_request: dict[str, Any] | None) -> str | None:
    """Convierte parsed_request en un texto legible de contexto para el LLM y logs."""
    if not parsed_request:
        return None
    claves_interes = (
        "objetivo_comercial",
        "intencion",
        "producto_o_categoria",
        "oferta_o_descuento",
        "vigencia",
        "tono",
        "intent",
        "topic_or_item",
        "period",
        "preferred_format",
    )
    partes = []
    for clave in claves_interes:
        val = parsed_request.get(clave)
        if val:
            partes.append(f"{clave}={val}")
    return "; ".join(partes) if partes else json.dumps(parsed_request, ensure_ascii=False)


def analizar_memoria_editorial(
    db,
    execution_id: str,
    *,
    business_profile_id: str | None = None,
    user_request: str | None = None,
    parsed_request: dict[str, Any] | None = None,
    context_pack: dict[str, Any] | None = None,
    correction_payload: dict[str, Any] | None = None,
    limite: int = DEFAULT_POST_LIMIT,
    iteration: int = 1,
    sincronizar_antes: bool = False,
    cliente_ig=None,
    dias_sync: int = 30,
    analyzer=None,
    incluir_imagenes: bool = True,
    min_posts: int = MIN_POSTS_FOR_RECOMMENDATIONS,
) -> dict[str, Any]:
    """Ejecuta el flujo de AG-MEM tras la recuperación de publicaciones.

    1. (Opcional, solo CLI/offline) Sincroniza publicaciones/métricas si `sincronizar_antes=True`.
    2. Recupera las últimas `limite` publicaciones (por defecto 5) desde SQLite.
    3. Envía los datos (y las imágenes locales si existen) al agente de IA para obtener
       un análisis editorial estructurado.
    4. Valida determinísticamente la salida (anti-alucinación y control de evidencia).
    5. Persiste los temas inferidos en `publicaciones.tema` y la traza en `ejecuciones_log`.
    6. Devuelve la respuesta lista para AG-ORQ:
       - Éxito: {"status": "ok", "agent_id": "AG-MEM", "data": {...}}
       - Error: {"status": "error", "message": "..."}
    """
    started_at = bd.ahora()
    solicitud_texto = user_request or _resumir_parsed_request(parsed_request)
    input_resumen = {
        "limite": limite,
        "business_profile_id": business_profile_id,
        "parsed_request": parsed_request,
        "user_request": solicitud_texto,
        "tiene_contexto_ag_ctx": context_pack is not None,
        "tiene_correction_payload": correction_payload is not None,
        "sincronizar_antes": sincronizar_antes,
    }
    sync_sources: list[dict[str, str]] = []
    warnings: list[str] = []

    try:
        # 1. Sincronización opcional previa (evitar en endpoint_invoke por SLA < 30s)
        if sincronizar_antes:
            if cliente_ig is None:
                from .instagram_client import InstagramClient
                cliente_ig = InstagramClient()
            sync_res = sincronizar(
                cliente_ig, db, dias=dias_sync, execution_id=execution_id
            )
            sync_sources = sync_res.get("data_sources", [])
            if sync_res.get("errores"):
                warnings.append(
                    f"Sincronización completada con {len(sync_res['errores'])} error(es) parcial(es) en insights."
                )

        # 2. Leer las últimas N publicaciones (default: 5)
        posts = publicaciones_recientes(db, limite=limite)

        # Caso 0 publicaciones: responder sin invocar LLM declarando falta de evidencia
        if not posts:
            warnings.append("No existen publicaciones registradas en AG-MEM todavía.")
            data_sources = _construir_data_sources(posts, sync_sources=sync_sources)
            finished_at = bd.ahora()
            data = {
                "execution_id": execution_id,
                "estado_evidencia": "sin evidencia suficiente",
                "total_publicaciones_analizadas": 0,
                "resumen_editorial": "No hay publicaciones previas registradas para esta cuenta.",
                "historial_relevante": [],
                "temas_a_evitar": [],
                "hashtags_saturados": [],
                "recomendaciones": [
                    {
                        "recomendacion": "Sin evidencia suficiente en el historial editorial; definir la primera publicación guiándose únicamente por el Perfil de Negocio (AG-CTX).",
                        "tipo": "evidencia_insuficiente",
                        "evidencia": {
                            "num_publicaciones": 0,
                            "metrica_usada": "sin evidencia suficiente",
                            "media_ids_referencia": [],
                            "detalle": "0 publicaciones encontradas en la base local de AG-MEM.",
                        },
                    }
                ],
                "data_sources": data_sources,
                "warnings": warnings,
                "started_at": started_at,
                "finished_at": finished_at,
            }
            resp = OrchestratorSuccessResponse(
                status="ok",
                agent_id=AGENT_ID,
                data=data,
            ).model_dump()
            bd.registrar_ejecucion(
                db,
                execution_id=execution_id,
                iteration=iteration,
                business_profile_id=business_profile_id,
                user_request=solicitud_texto,
                input_recibido=input_resumen,
                fuentes_consultadas=data_sources,
                output_generado=data,
                inicio=started_at,
                fin=finished_at,
                agente_siguiente=NEXT_AGENT_ID,
                estado="ok",
            )
            db.commit()
            return resp

        # 3. Enviar las últimas N publicaciones al agente de IA
        ai = analyzer or GeminiEditorialAnalyzer(incluir_imagenes=incluir_imagenes)
        analizar_kwargs: dict[str, Any] = {
            "posts": posts,
            "user_request": solicitud_texto,
            "context_pack": context_pack,
            "min_posts": min_posts,
        }
        if correction_payload is not None:
            analizar_kwargs["correction_payload"] = correction_payload
        analisis, llm_meta = ai.analizar(**analizar_kwargs)

        # 4. Verificación determinística anti-alucinación
        analisis, val_warnings = validar_y_sanitizar_analisis(
            analisis, posts, min_posts=min_posts
        )
        warnings.extend(val_warnings)

        # 5. Guardar los temas inferidos en publicaciones.tema
        temas_por_id = {
            item.media_id: item.tema for item in analisis.historial_relevante if item.tema
        }
        bd.actualizar_temas(db, temas_por_id)

        # 6. Empaquetar respuesta en formato oficial AG-ORQ
        data_sources = _construir_data_sources(posts, sync_sources=sync_sources, llm_meta=llm_meta)
        finished_at = bd.ahora()
        data = analisis.model_dump()
        data["execution_id"] = execution_id
        data["total_publicaciones_analizadas"] = len(posts)
        data["data_sources"] = data_sources
        data["warnings"] = warnings
        data["started_at"] = started_at
        data["finished_at"] = finished_at

        resp = OrchestratorSuccessResponse(
            status="ok",
            agent_id=AGENT_ID,
            data=data,
        ).model_dump()

        bd.registrar_ejecucion(
            db,
            execution_id=execution_id,
            iteration=iteration,
            business_profile_id=business_profile_id,
            user_request=solicitud_texto,
            input_recibido=input_resumen,
            fuentes_consultadas=data_sources,
            output_generado=data,
            inicio=started_at,
            fin=finished_at,
            agente_siguiente=NEXT_AGENT_ID,
            estado="ok",
        )
        db.commit()
        return resp

    except IGError as e:
        finished_at = bd.ahora()
        msg_limpio = limpiar_token(e.message)
        err_dict = {"code": e.code, "message": msg_limpio, "retryable": e.retryable}
        resp = OrchestratorErrorResponse(
            status="error",
            message=f"[{e.code}] {msg_limpio}",
        ).model_dump()
        bd.registrar_ejecucion(
            db,
            execution_id=execution_id,
            iteration=iteration,
            business_profile_id=business_profile_id,
            user_request=solicitud_texto,
            input_recibido=input_resumen,
            fuentes_consultadas=_construir_data_sources([], sync_sources=sync_sources),
            output_generado=None,
            inicio=started_at,
            fin=finished_at,
            agente_siguiente=None,
            estado="error",
            error=err_dict,
        )
        db.commit()
        return resp

    except Exception as e:
        finished_at = bd.ahora()
        msg_limpio = limpiar_token(str(e))
        err_dict = {"code": "INTERNAL_ERROR", "message": msg_limpio, "retryable": False}
        resp = OrchestratorErrorResponse(
            status="error",
            message=f"Error interno en AG-MEM: {msg_limpio}",
        ).model_dump()
        bd.registrar_ejecucion(
            db,
            execution_id=execution_id,
            iteration=iteration,
            business_profile_id=business_profile_id,
            user_request=solicitud_texto,
            input_recibido=input_resumen,
            fuentes_consultadas=_construir_data_sources([], sync_sources=sync_sources),
            output_generado=None,
            inicio=started_at,
            fin=finished_at,
            agente_siguiente=None,
            estado="error",
            error=err_dict,
        )
        db.commit()
        return resp


def procesar_solicitud_orquestador(
    payload: dict[str, Any],
    *,
    db=None,
    limite: int = DEFAULT_POST_LIMIT,
    analyzer=None,
    incluir_imagenes: bool = True,
) -> dict[str, Any]:
    """Punto de entrada estándar para el JSON enviado por AG-ORQ (Guía de Integración).

    Nota SLA (< 30 000 ms): nunca ejecuta sincronización síncrona con Instagram Graph API
    durante esta llamada; lee únicamente el historial persistido en SQLite.
    """
    started_at = bd.ahora()
    db_conn = db or bd.abrir_db()
    debe_cerrar = db is None

    try:
        try:
            req = OrchestratorRequest.model_validate(payload)
        except ValidationError as e:
            finished_at = bd.ahora()
            exec_id = str((payload or {}).get("execution_id") or "UNKNOWN") if isinstance(payload, dict) else "UNKNOWN"
            primer_err = e.errors()[0]
            campo = ".".join(str(x) for x in primer_err.get("loc", ()))
            detalle = f"{campo}: {primer_err['msg']}" if campo else primer_err["msg"]
            msg = f"Solicitud inválida según contrato AG-ORQ ({detalle})"
            resp = OrchestratorErrorResponse(status="error", message=msg).model_dump()
            bd.registrar_ejecucion(
                db_conn,
                execution_id=exec_id,
                input_recibido=payload if isinstance(payload, dict) else {"raw": str(payload)},
                fuentes_consultadas=[],
                output_generado=None,
                inicio=started_at,
                fin=finished_at,
                agente_siguiente=None,
                estado="error",
                error={"code": "INVALID_INPUT", "message": msg, "retryable": False},
            )
            db_conn.commit()
            return resp

        business_profile_id = req.business_profile_id or req.parsed_request.business_profile_id
        context_pack = req.contexto_previo.get("AG-CTX") if isinstance(req.contexto_previo, dict) else None
        parsed_dict = req.parsed_request.model_dump(exclude_none=True)

        return analizar_memoria_editorial(
            db_conn,
            execution_id=req.execution_id,
            business_profile_id=business_profile_id,
            user_request=req.texto_original,
            parsed_request=parsed_dict,
            context_pack=context_pack,
            correction_payload=req.correction_payload,
            limite=limite,
            iteration=req.iteration,
            sincronizar_antes=False,
            analyzer=analyzer,
            incluir_imagenes=incluir_imagenes,
        )
    finally:
        if debe_cerrar:
            db_conn.close()
