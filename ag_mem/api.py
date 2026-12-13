"""Servidor HTTP FastAPI de AG-MEM para integración con el Orquestador (AG-ORQ).

Expone los endpoints requeridos por el Contrato v1.0 de AG-ORQ:
- POST /v1/memory/analyze   (endpoint_invoke — Paso 2: Memoria Histórica)
- POST /v1/memory/register  (cierre post-publicación — Sección 02 tras AG-PUB)
- GET  /health              (endpoint_health)

Ejecución:
    uvicorn ag_mem.api:app --host 0.0.0.0 --port 8000
    # o:
    python -m ag_mem serve
"""
from __future__ import annotations

import os
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .config import AGENT_ID
from .db import abrir_db
from .errors import limpiar_token
from .pipeline import procesar_registro_publicacion, procesar_solicitud_orquestador
from .schemas import (
    ContractError,
    OrchestratorErrorResponse,
    OrchestratorRequest,
    OrchestratorSuccessResponse,
    PostPublicationRegisterRequest,
)


def _status_code_para_error(res: dict[str, Any]) -> int:
    err = res.get("error") or {}
    code = err.get("code") if isinstance(err, dict) else None
    message = str(res.get("message", ""))
    if code == "TIMEOUT" or message.startswith("[TIMEOUT]"):
        return 504
    if code == "INVALID_INPUT" or message.startswith("[INVALID_INPUT]"):
        return 400
    return 500


def create_app(
    *,
    db_factory: Callable[[], Any] | None = None,
    analyzer: Any = None,
    incluir_imagenes: bool = True,
) -> FastAPI:
    """Crea la instancia FastAPI de AG-MEM (permite inyectar DB y analyzer en pruebas)."""
    app = FastAPI(
        title="AG-MEM — Agente de Memoria Editorial y Desempeño",
        version="1.0.0",
        description="Endpoints oficiales de AG-MEM (Contrato v1.0) para integración con AG-ORQ.",
    )

    get_db = db_factory or abrir_db

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_request: Request, exc: RequestValidationError):
        errores = exc.errors()
        if errores:
            primer = errores[0]
            loc = ".".join(str(x) for x in primer.get("loc", ()) if x != "body")
            detalle = f"{loc}: {primer.get('msg', 'inválido')}" if loc else primer.get("msg", "inválido")
        else:
            detalle = "JSON de solicitud inválido"
        msg = f"Solicitud inválida según contrato AG-ORQ ({detalle})"
        body = OrchestratorErrorResponse(
            status="failed",
            agent_id=AGENT_ID,
            message=msg,
            error=ContractError(code="INVALID_INPUT", message=msg, retryable=False),
        ).model_dump()
        return JSONResponse(status_code=422, content=body)

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception):
        msg = f"Error interno no controlado en AG-MEM: {limpiar_token(str(exc))}"
        body = OrchestratorErrorResponse(
            status="failed",
            agent_id=AGENT_ID,
            message=msg,
            error=ContractError(code="INTERNAL_ERROR", message=msg, retryable=False),
        ).model_dump()
        return JSONResponse(status_code=500, content=body)

    @app.get("/", tags=["Operaciones"])
    def root():
        """Endpoint raíz para health-check de plataformas PaaS (e.g. Hugging Face Spaces)."""
        return {
            "service": "AG-MEM",
            "version": "1.0.0",
            "status": "ok",
            "endpoints": {
                "health": "/health",
                "docs": "/docs",
                "analyze": "/v1/memory/analyze",
                "register": "/v1/memory/register",
            },
        }

    @app.get("/health", tags=["Operaciones"])
    def health_check():
        """endpoint_health: verifica operatividad de AG-MEM y conectividad con SQLite."""
        db = None
        try:
            db = get_db()
            db.execute("SELECT 1").fetchone()
        except Exception as exc:
            msg = f"Base de datos no disponible: {limpiar_token(str(exc))}"
            body = OrchestratorErrorResponse(
                status="failed",
                agent_id=AGENT_ID,
                message=msg,
                error=ContractError(code="INTERNAL_ERROR", message=msg, retryable=True),
            ).model_dump()
            return JSONResponse(status_code=503, content=body)
        finally:
            if db is not None and db_factory is None:
                db.close()

        gemini_ok = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
        return {
            "status": "ok",
            "agent_id": AGENT_ID,
            "database": "ok",
            "gemini_configured": gemini_ok,
        }

    @app.post(
        "/v1/memory/analyze",
        tags=["Orquestador"],
        response_model=OrchestratorSuccessResponse,
        responses={
            400: {"model": OrchestratorErrorResponse},
            422: {"model": OrchestratorErrorResponse},
            500: {"model": OrchestratorErrorResponse},
            504: {"model": OrchestratorErrorResponse},
        },
    )
    def invoke_memory_analyze(req: OrchestratorRequest):
        """endpoint_invoke: ejecuta el Paso 2 (Memoria Histórica) bajo el Contrato v1.0 de AG-ORQ."""
        db = get_db()
        try:
            res = procesar_solicitud_orquestador(
                req.model_dump(),
                db=db,
                analyzer=analyzer,
                incluir_imagenes=incluir_imagenes,
            )
        finally:
            if db_factory is None:
                db.close()

        if res.get("status") == "failed":
            code = _status_code_para_error(res)
            return JSONResponse(status_code=code, content=res)

        return JSONResponse(status_code=200, content=res)

    @app.post(
        "/v1/memory/register",
        tags=["Orquestador"],
        response_model=OrchestratorSuccessResponse,
        responses={
            400: {"model": OrchestratorErrorResponse},
            422: {"model": OrchestratorErrorResponse},
            500: {"model": OrchestratorErrorResponse},
        },
    )
    def register_post_publication(req: PostPublicationRegisterRequest):
        """Cierre post-publicación (Sección 02): registra la publicación creada por AG-PUB."""
        db = get_db()
        try:
            res = procesar_registro_publicacion(
                req.model_dump(),
                db=db,
                descargar_imagen=incluir_imagenes,
            )
        finally:
            if db_factory is None:
                db.close()

        if res.get("status") == "failed":
            code = _status_code_para_error(res)
            return JSONResponse(status_code=code, content=res)

        return JSONResponse(status_code=200, content=res)

    return app


app = create_app()
