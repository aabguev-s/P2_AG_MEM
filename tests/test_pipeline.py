"""Pruebas unitarias y de integración del flujo post-recuperación de AG-MEM (Contrato AG-ORQ)."""
import json
import os
import tempfile
import unittest

from ag_mem import db as bd
from ag_mem.ai_analyzer import GeminiEditorialAnalyzer, validar_y_sanitizar_analisis
from ag_mem.config import LLM_TIMEOUT_SECONDS
from ag_mem.errors import IGError
from ag_mem.pipeline import (
    analizar_memoria_editorial,
    procesar_registro_publicacion,
    procesar_solicitud_orquestador,
)
from ag_mem.schemas import (
    AnalisisEditorialLLM,
    EvidenciaRecomendacion,
    OrchestratorErrorResponse,
    OrchestratorSuccessResponse,
    PublicacionAnalizada,
    RecomendacionEditorial,
    TemaEvitar,
)


def _insertar_post(db, media_id, fecha, formato, caption, hashtags=None, metricas=None, imagen_local=None):
    bd.upsert_sincronizada(
        db,
        {
            "media_id": media_id,
            "fecha": fecha,
            "formato": formato,
            "caption": caption,
            "hashtags": json.dumps(hashtags or []),
            "enlace": f"https://www.instagram.com/p/{media_id}/",
            "imagen_url": None,
            "imagen_local": imagen_local,
            "ultima_sync": bd.ahora(),
        },
    )
    if metricas:
        bd.guardar_metricas(db, media_id, metricas)
    db.commit()


class FakeAnalyzer:
    """Stub determinístico para probar el flujo sin llamadas de red."""

    def __init__(self, analisis: AnalisisEditorialLLM | None = None, error: Exception | None = None):
        self._analisis = analisis
        self._error = error
        self.called_with_posts = None
        self.called_with_context_pack = None
        self.called_with_user_request = None
        self.called_with_correction_payload = None

    def analizar(self, posts, user_request=None, context_pack=None, correction_payload=None, min_posts=3):
        self.called_with_posts = posts
        self.called_with_user_request = user_request
        self.called_with_context_pack = context_pack
        self.called_with_correction_payload = correction_payload
        if self._error:
            raise self._error
        return self._analisis, {
            "provider": "fake",
            "model": "gemini-2.5-flash",
            "latency_ms": 12,
            "images_attached": 0,
        }


class TestAGMemPipeline(unittest.TestCase):
    def setUp(self):
        self.db = bd.abrir_db(":memory:")

    def tearDown(self):
        self.db.close()

    def test_llm_timeout_respects_ag_orq_30s_sla(self):
        self.assertLess(LLM_TIMEOUT_SECONDS, 30)

    def test_empty_db_returns_sin_evidencia_without_calling_llm(self):
        fake = FakeAnalyzer(error=AssertionError("No debe invocar al LLM con 0 posts"))
        res = analizar_memoria_editorial(self.db, execution_id="EXE-0001", analyzer=fake)

        OrchestratorSuccessResponse.model_validate(res)
        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["agent_id"], "AG-MEM")
        self.assertEqual(res["execution_id"], "EXE-0001")
        self.assertEqual(res["output"], res["data"])
        self.assertEqual(res["output"]["estado_evidencia"], "sin evidencia suficiente")
        self.assertEqual(res["output"]["total_publicaciones_analizadas"], 0)
        self.assertEqual(res["output"]["historial_relevante"], [])
        self.assertNotIn("data_sources", res["output"])
        self.assertNotIn("warnings", res["output"])
        self.assertIsInstance(res["data_sources"], list)
        self.assertGreaterEqual(len(res["warnings"]), 1)
        self.assertIsNone(fake.called_with_posts)

        trace = self.db.execute("SELECT * FROM ejecuciones_log WHERE execution_id='EXE-0001'").fetchone()
        self.assertIsNotNone(trace)
        self.assertEqual(trace["estado"], "completed")
        self.assertEqual(trace["agente_siguiente"], "AG-EST")

    def test_five_posts_with_metrics_full_ag_orq_contract_and_theme_persistence(self):
        for i in range(1, 7):  # Insertar 6 posts, debe analizar solo los últimos 5
            _insertar_post(
                self.db,
                media_id=f"M-{i}",
                fecha=f"2026-11-0{i}T12:00:00+0000",
                formato="REELS" if i % 2 == 0 else "FEED",
                caption=f"Publicación de prueba #{i} #oferta #marca",
                hashtags=["#oferta", "#marca"],
                metricas={"reach": 1000 * i, "likes": 50 * i, "saved": 10 * i, "total_interactions": 80 * i},
            )

        analisis_mock = AnalisisEditorialLLM(
            estado_evidencia="suficiente",
            resumen_editorial="Se publicaron 5 piezas recientes alternando FEED y REELS con foco en ofertas.",
            historial_relevante=[
                PublicacionAnalizada(
                    media_id=f"M-{i}",
                    fecha=f"2026-11-0{i}T12:00:00+0000",
                    tema=f"Tema {i}",
                    formato="REELS" if i % 2 == 0 else "FEED",
                    resumen_contenido=f"Contenido {i}",
                    hashtags=["#oferta", "#marca"],
                    metricas_resumen=f"reach={1000 * i}, total_interactions={80 * i}",
                )
                for i in range(6, 1, -1)
            ],
            temas_a_evitar=[
                TemaEvitar(
                    tema="Promociones repetitivas",
                    motivo="Apareció en las últimas 5 publicaciones.",
                    evidencia_media_ids=["M-6", "M-5"],
                )
            ],
            hashtags_saturados=["#oferta"],
            recomendaciones=[
                RecomendacionEditorial(
                    recomendacion="Priorizar formato REELS con enfoque educativo en lugar de descuento directo.",
                    tipo="formato",
                    evidencia=EvidenciaRecomendacion(
                        num_publicaciones=5,
                        metrica_usada="reach",
                        media_ids_referencia=["M-6", "M-4", "M-2"],
                        detalle="Los REELS alcanzaron mayor reach promedio.",
                    ),
                )
            ],
        )

        fake = FakeAnalyzer(analisis=analisis_mock)
        # Payload exacto de la Sección 3 de la Guía de Integración AG-ORQ
        req_payload = {
            "execution_id": "EXE-0007",
            "business_profile_id": "BP-001",
            "iteration": 1,
            "parsed_request": {
                "intent": "promocionar",
                "topic_or_item": "20% de descuento",
                "period": "este fin de semana",
                "preferred_format": None,
                "business_profile_id": "BP-001",
            },
            "contexto_previo": {
                "AG-CTX": {
                    "status": "ok",
                    "agent_id": "AG-CTX",
                    "data": {"empresa": "Demo Corp", "industria": "Servicios"},
                }
            },
            "correction_payload": None,
        }
        res = procesar_solicitud_orquestador(req_payload, db=self.db, analyzer=fake)

        OrchestratorSuccessResponse.model_validate(res)
        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["agent_id"], "AG-MEM")
        self.assertEqual(res["execution_id"], "EXE-0007")
        self.assertEqual(len(fake.called_with_posts), 5)
        self.assertEqual(fake.called_with_context_pack, req_payload["contexto_previo"]["AG-CTX"])
        self.assertIn("promocionar", fake.called_with_user_request)
        self.assertEqual(res["output"], res["data"])
        self.assertEqual(res["output"]["total_publicaciones_analizadas"], 5)
        self.assertEqual(res["output"]["estado_evidencia"], "suficiente")
        self.assertEqual(len(res["output"]["historial_relevante"]), 5)
        self.assertNotIn("data_sources", res["output"])
        self.assertNotIn("warnings", res["output"])
        self.assertTrue(any(ds["source"] == "agmem.publicaciones" for ds in res["data_sources"]))
        self.assertTrue(any(ds["source"] == "agmem.metricas" for ds in res["data_sources"]))

        # Verificar persistencia del tema en SQLite
        row = self.db.execute("SELECT tema FROM publicaciones WHERE media_id='M-6'").fetchone()
        self.assertEqual(row["tema"], "Tema 6")

    def test_anti_hallucination_strips_fake_ids_and_enforces_sin_evidencia(self):
        _insertar_post(
            self.db,
            media_id="M-REAL-1",
            fecha="2026-11-15T01:44:54+0000",
            formato="FEED",
            caption="Test Image",
            metricas=None,
        )
        analisis_con_alucinacion = AnalisisEditorialLLM(
            estado_evidencia="suficiente",  # el LLM se equivocó, solo hay 1 post sin métricas
            resumen_editorial="Resumen",
            historial_relevante=[
                PublicacionAnalizada(
                    media_id="M-REAL-1",
                    fecha="2026-11-15T01:44:54+0000",
                    tema="Prueba",
                    formato="FEED",
                    resumen_contenido="Imagen de prueba",
                    hashtags=[],
                    metricas_resumen="reach=9999",  # alucinación: no hay métricas
                ),
                PublicacionAnalizada(
                    media_id="M-INVENTADO",
                    fecha="2026-11-14T00:00:00+0000",
                    tema="Inventado",
                    formato="REELS",
                    resumen_contenido="No existe",
                    hashtags=[],
                    metricas_resumen="reach=500",
                ),
            ],
            temas_a_evitar=[
                TemaEvitar(tema="Prueba", motivo="Reciente", evidencia_media_ids=["M-REAL-1", "M-INVENTADO"])
            ],
            hashtags_saturados=[],
            recomendaciones=[],
        )

        posts = [{"media_id": "M-REAL-1", "metricas": None}]
        limpio, warns = validar_y_sanitizar_analisis(analisis_con_alucinacion, posts, min_posts=3)

        self.assertEqual(limpio.estado_evidencia, "sin evidencia suficiente")
        self.assertEqual([h.media_id for h in limpio.historial_relevante], ["M-REAL-1"])
        self.assertEqual(limpio.historial_relevante[0].metricas_resumen, "sin evidencia suficiente")
        self.assertEqual(limpio.temas_a_evitar[0].evidencia_media_ids, ["M-REAL-1"])
        self.assertGreaterEqual(len(warns), 3)

    def test_invalid_orchestrator_request_returns_error_contract(self):
        res = procesar_solicitud_orquestador({"iteration": 1}, db=self.db)  # falta execution_id
        OrchestratorErrorResponse.model_validate(res)
        self.assertEqual(res["status"], "failed")
        self.assertIn("execution_id", res["message"])

    def test_llm_error_is_wrapped_in_error_contract_and_logged(self):
        _insertar_post(self.db, "M-1", "2026-11-15T01:44:54+0000", "FEED", "Post 1")
        fake = FakeAnalyzer(error=IGError("LLM_ERROR", "Quota exceeded", retryable=True))
        res = analizar_memoria_editorial(self.db, execution_id="EXE-ERR-1", analyzer=fake)

        OrchestratorErrorResponse.model_validate(res)
        self.assertEqual(res["status"], "failed")
        self.assertIn("Quota exceeded", res["message"])
        self.assertEqual(res["error"]["code"], "LLM_ERROR")

        trace = self.db.execute("SELECT * FROM ejecuciones_log WHERE execution_id='EXE-ERR-1'").fetchone()
        self.assertEqual(trace["estado"], "failed")

    def test_post_publication_register_persists_and_confirms(self):
        payload = {
            "execution_id": "EXE-PUB-01",
            "business_profile_id": "BP-001",
            "input": {
                "media_id": "18999999999999999",
                "permalink": "https://www.instagram.com/p/C999999/",
                "caption": "Nuevo lanzamiento #novedad #marca",
                "formato": "REELS",
                "tema": "Lanzamiento de producto",
                "fecha": "2026-12-11T15:00:00+00:00",
            },
        }
        res = procesar_registro_publicacion(payload, db=self.db, descargar_imagen=False)
        OrchestratorSuccessResponse.model_validate(res)
        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["execution_id"], "EXE-PUB-01")
        self.assertTrue(res["output"]["registro_confirmado"])
        self.assertEqual(res["output"], res["data"])
        self.assertEqual(res["output"]["media_id"], "18999999999999999")
        self.assertEqual(res["data_sources"][0]["source"], "agmem.publicaciones")

        row = self.db.execute(
            "SELECT * FROM publicaciones WHERE media_id='18999999999999999'"
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["execution_id"], "EXE-PUB-01")
        self.assertEqual(row["origen"], "contrato")
        self.assertEqual(row["enlace"], "https://www.instagram.com/p/C999999/")
        self.assertEqual(row["tema"], "Lanzamiento de producto")
        self.assertEqual(json.loads(row["hashtags"]), ["#marca", "#novedad"])

    def test_multimodal_payload_attaches_local_image(self):
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            tmp.write(b"\xff\xd8\xff\xe0FAKEJPEG")
            img_path = tmp.name
        try:
            analyzer = GeminiEditorialAnalyzer(api_key="dummy-key", incluir_imagenes=True)
            posts = [
                {
                    "media_id": "M-IMG-1",
                    "fecha": "2026-11-15T01:44:54+0000",
                    "formato": "FEED",
                    "caption": "Test",
                    "hashtags": [],
                    "imagen": {"url": "https://example.com/a.jpg", "local": img_path},
                    "metricas": None,
                }
            ]
            partes = analyzer._construir_contenidos(posts)
            self.assertEqual(len(partes), 3)  # prompt JSON + etiqueta media_id + Part imagen
            self.assertIn("M-IMG-1", partes[1])
            self.assertEqual(partes[2].inline_data.mime_type, "image/jpeg")
        finally:
            os.unlink(img_path)


if __name__ == "__main__":
    unittest.main()
