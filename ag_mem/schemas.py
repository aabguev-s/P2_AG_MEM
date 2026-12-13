"""Esquemas Pydantic v2 para la salida estructurada de IA y el contrato con AG-ORQ."""
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ---------- Salida estructurada del agente de IA (Gemini Structured Outputs) ----------

class PublicacionAnalizada(BaseModel):
    """Resumen editorial estructurado de una publicación reciente."""
    media_id: str = Field(..., description="ID exacto de la publicación proveniente de la base de datos.")
    fecha: str = Field(..., description="Fecha ISO de la publicación tal como viene en los datos.")
    tema: str = Field(..., description="Tema principal identificado a partir del caption, hashtags e imagen.")
    formato: str = Field(..., description="Formato de la publicación (FEED, REELS, CAROUSEL_ALBUM, etc.).")
    resumen_contenido: str = Field(..., description="Descripción concisa de qué se comunicó y qué muestra la imagen.")
    hashtags: list[str] = Field(default_factory=list, description="Hashtags exactos usados en la publicación.")
    metricas_resumen: str = Field(
        ...,
        description="Resumen factual de métricas disponibles o 'sin evidencia suficiente' si metricas es null.",
    )


class TemaEvitar(BaseModel):
    """Tema o enfoque que conviene evitar para no repetir ni saturar a la audiencia."""
    tema: str = Field(..., description="Tema o ángulo reciente que no debe repetirse de inmediato.")
    motivo: str = Field(..., description="Razón basada en el historial (repetición, fecha reciente o saturación).")
    evidencia_media_ids: list[str] = Field(
        default_factory=list,
        description="Lista de media_id exactos que sustentan por qué evitar este tema.",
    )


class EvidenciaRecomendacion(BaseModel):
    """Evidencia verificable que sustenta una recomendación editorial."""
    num_publicaciones: int = Field(..., ge=0, description="Cantidad exacta de publicaciones analizadas para esta evidencia.")
    metrica_usada: str = Field(
        ...,
        description="Métrica utilizada (ej. 'reach', 'total_interactions', 'frecuencia_tematica') o 'sin evidencia suficiente'.",
    )
    media_ids_referencia: list[str] = Field(
        default_factory=list,
        description="media_id exactos de las publicaciones que respaldan la recomendación.",
    )
    detalle: str = Field(..., description="Explicación factual corta de los datos observados.")


class RecomendacionEditorial(BaseModel):
    """Recomendación accionable para AG-EST (Estratega de Contenido) vía Orquestador."""
    recomendacion: str = Field(..., description="Acción o criterio concreto para la próxima publicación.")
    tipo: Literal["tema", "formato", "hashtags", "enfoque", "evidencia_insuficiente"] = Field(
        ...,
        description="Categoría de la recomendación.",
    )
    evidencia: EvidenciaRecomendacion


class AnalisisEditorialLLM(BaseModel):
    """Esquema exacto que debe devolver el modelo de IA al analizar las últimas publicaciones."""
    estado_evidencia: Literal["suficiente", "sin evidencia suficiente"] = Field(
        ...,
        description="'sin evidencia suficiente' si hay pocas publicaciones o faltan métricas para concluir desempeño.",
    )
    resumen_editorial: str = Field(
        ...,
        description="Síntesis ejecutiva para el Orquestador y AG-EST sobre qué se ha publicado recientemente.",
    )
    historial_relevante: list[PublicacionAnalizada] = Field(default_factory=list)
    temas_a_evitar: list[TemaEvitar] = Field(default_factory=list)
    hashtags_saturados: list[str] = Field(default_factory=list)
    recomendaciones: list[RecomendacionEditorial] = Field(default_factory=list)


# ---------- Contrato de Integración con el Orquestador (AG-ORQ) ----------

class DataSource(BaseModel):
    source: str
    ref: str


class ContractError(BaseModel):
    code: Literal[
        "TIMEOUT",
        "INVALID_INPUT",
        "DATA_NOT_FOUND",
        "LLM_ERROR",
        "EXTERNAL_API_ERROR",
        "INTERNAL_ERROR",
    ]
    message: str
    retryable: bool = False


class ParsedRequest(BaseModel):
    """Solicitud estructurada (parsed_request) enviada por AG-ORQ.

    Soporta tanto el esquema actual de ORQ-IA-Parser-Guardrail (claves en español)
    como el esquema de la Guía de Integración (claves en inglés).
    """
    model_config = ConfigDict(extra="allow")

    # Claves actuales de ORQ-IA-Parser-Guardrail (Retail-Content-Factory)
    valido: Optional[bool] = None
    intencion: Optional[str] = None
    objetivo_comercial: Optional[str] = None
    producto_o_categoria: Optional[str] = None
    oferta_o_descuento: Optional[str] = None
    vigencia: Optional[str] = None
    canales_sugeridos: Optional[list[str]] = None
    tono: Optional[str] = None

    # Claves de la Guía de Integración de 7 agentes
    intent: Optional[str] = None
    topic_or_item: Optional[str] = None
    period: Optional[str] = None
    preferred_format: Optional[str] = None
    business_profile_id: Optional[str] = None


class OrchestratorRequest(BaseModel):
    """Solicitud entrante enviada por AG-ORQ a AG-MEM (Paso 2).

    Acepta `parsed_request` y `contexto_previo` tanto dentro de `input` (Contrato v1.0)
    como en la raíz del payload (compatibilidad directa con AG-ORQ-Main.json).
    """
    model_config = ConfigDict(extra="allow")

    execution_id: str = Field(..., min_length=1)
    business_profile_id: Optional[str] = None
    contract_version: Optional[str] = "1.0"
    texto_original: Optional[str] = None
    iteration: int = Field(default=1, ge=1)
    input: Optional[dict[str, Any]] = None
    parsed_request: ParsedRequest = Field(default_factory=ParsedRequest)
    contexto_previo: dict[str, Any] = Field(default_factory=dict)
    correction_payload: Optional[dict[str, Any]] = None

    @model_validator(mode="before")
    @classmethod
    def _extraer_campos_desde_input(cls, data: Any) -> Any:
        """Promueve campos desde `input` (Contrato v1.0) si no vienen en la raíz."""
        if not isinstance(data, dict):
            return data
        inp = data.get("input")
        if not isinstance(inp, dict):
            return data

        merged = dict(data)
        if not merged.get("parsed_request") and inp.get("parsed_request") is not None:
            merged["parsed_request"] = inp["parsed_request"]
        if not merged.get("contexto_previo") and inp.get("contexto_previo") is not None:
            merged["contexto_previo"] = inp["contexto_previo"]
        if not merged.get("texto_original") and inp.get("texto_original") is not None:
            merged["texto_original"] = inp["texto_original"]
        if not merged.get("business_profile_id") and inp.get("business_profile_id") is not None:
            merged["business_profile_id"] = inp["business_profile_id"]
        if merged.get("correction_payload") is None and inp.get("correction_payload") is not None:
            merged["correction_payload"] = inp["correction_payload"]
        return merged

    @field_validator("execution_id")
    @classmethod
    def _validar_execution_id_no_vacio(cls, v: str) -> str:
        limpio = v.strip()
        if not limpio:
            raise ValueError("execution_id no puede estar vacío")
        return limpio

    @field_validator("iteration", mode="before")
    @classmethod
    def _normalizar_iteration(cls, v: Any) -> Any:
        return 1 if v is None else v

    @field_validator("parsed_request", mode="before")
    @classmethod
    def _normalizar_parsed_request(cls, v: Any) -> Any:
        return {} if v is None else v

    @field_validator("contexto_previo", mode="before")
    @classmethod
    def _normalizar_contexto_previo(cls, v: Any) -> Any:
        return {} if v is None else v


class PostPublicationRegisterRequest(BaseModel):
    """Solicitud de cierre post-publicación enviada por AG-ORQ tras AG-PUB (Sección 02).

    Acepta los campos de la publicación tanto dentro de `input` (Contrato v1.0)
    como directamente en la raíz del JSON.
    """
    model_config = ConfigDict(extra="allow")

    execution_id: str = Field(..., min_length=1)
    business_profile_id: Optional[str] = None
    contract_version: Optional[str] = "1.0"
    iteration: int = Field(default=1, ge=1)
    input: Optional[dict[str, Any]] = None

    media_id: str = Field(..., min_length=1)
    permalink: Optional[str] = None
    caption: Optional[str] = None
    formato: Optional[str] = None
    tema: Optional[str] = None
    fecha: Optional[str] = None
    hashtags: Optional[list[str]] = None
    asset_url: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _extraer_y_normalizar_campos(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        merged = dict(data)
        inp = merged.get("input")
        if isinstance(inp, dict):
            for key in (
                "business_profile_id",
                "media_id",
                "permalink",
                "enlace",
                "caption",
                "formato",
                "format",
                "media_type",
                "media_product_type",
                "tema",
                "topic",
                "fecha",
                "published_at",
                "timestamp",
                "hashtags",
                "asset_url",
                "media_url",
                "image_url",
            ):
                if merged.get(key) is None and inp.get(key) is not None:
                    merged[key] = inp[key]

        # Normalizar alias frecuentes de AG-PUB / Meta / AG-ORQ
        if merged.get("permalink") is None and merged.get("enlace") is not None:
            merged["permalink"] = merged["enlace"]
        if merged.get("formato") is None:
            merged["formato"] = (
                merged.get("format")
                or merged.get("media_product_type")
                or merged.get("media_type")
            )
        if merged.get("tema") is None and merged.get("topic") is not None:
            merged["tema"] = merged["topic"]
        if merged.get("fecha") is None:
            merged["fecha"] = merged.get("published_at") or merged.get("timestamp")
        if merged.get("asset_url") is None:
            merged["asset_url"] = merged.get("media_url") or merged.get("image_url")
        return merged

    @field_validator("execution_id", "media_id")
    @classmethod
    def _validar_id_no_vacio(cls, v: str) -> str:
        limpio = v.strip()
        if not limpio:
            raise ValueError("el campo no puede estar vacío")
        return limpio

    @field_validator("iteration", mode="before")
    @classmethod
    def _normalizar_iteration(cls, v: Any) -> Any:
        return 1 if v is None else v


class OrchestratorSuccessResponse(BaseModel):
    """Respuesta exitosa estándar devuelta por AG-MEM a AG-ORQ (Contrato v1.0, status='completed')."""
    status: Literal["completed"] = "completed"
    agent_id: str = "AG-MEM"
    execution_id: Optional[str] = None
    output: dict[str, Any]
    data: dict[str, Any]
    data_sources: list[DataSource] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    started_at: Optional[str] = None
    finished_at: Optional[str] = None


class OrchestratorErrorResponse(BaseModel):
    """Respuesta de error controlado devuelta por AG-MEM a AG-ORQ (Contrato v1.0, status='failed')."""
    status: Literal["failed"] = "failed"
    agent_id: str = "AG-MEM"
    message: str
    error: Optional[ContractError] = None
    data_sources: list[DataSource] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


OrchestratorResponse = OrchestratorSuccessResponse | OrchestratorErrorResponse
