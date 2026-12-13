"""Pruebas HTTP de los endpoints FastAPI de AG-MEM (cumplimiento con Guía de Integración AG-ORQ)."""
import unittest

from fastapi.testclient import TestClient

from ag_mem import db as bd
from ag_mem.api import create_app
from ag_mem.errors import IGError
from ag_mem.schemas import (
    AnalisisEditorialLLM,
    EvidenciaRecomendacion,
    PublicacionAnalizada,
    RecomendacionEditorial,
    TemaEvitar,
)
from tests.test_pipeline import FakeAnalyzer, _insertar_post


class TestAGMemAPI(unittest.TestCase):
    def setUp(self):
        self.db = bd.abrir_db(":memory:")

    def tearDown(self):
        self.db.close()

    def test_health_endpoint_returns_200_ok(self):
        app = create_app(db_factory=lambda: self.db)
        client = TestClient(app)

        r = client.get("/health")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["agent_id"], "AG-MEM")
        self.assertEqual(body["database"], "ok")

    def test_invoke_endpoint_matches_ag_orq_contract(self):
        for i in range(1, 4):
            _insertar_post(
                self.db,
                media_id=f"POST-{i}",
                fecha=f"2026-11-0{i}T12:00:00+0000",
                formato="FEED",
                caption=f"Post {i} #promo",
                hashtags=["#promo"],
                metricas={"reach": 500 * i, "likes": 25 * i, "total_interactions": 40 * i},
            )

        analisis_mock = AnalisisEditorialLLM(
            estado_evidencia="suficiente",
            resumen_editorial="3 publicaciones recientes con foco promocional.",
            historial_relevante=[
                PublicacionAnalizada(
                    media_id=f"POST-{i}",
                    fecha=f"2026-11-0{i}T12:00:00+0000",
                    tema=f"Promo {i}",
                    formato="FEED",
                    resumen_contenido=f"Detalle {i}",
                    hashtags=["#promo"],
                    metricas_resumen=f"reach={500 * i}",
                )
                for i in range(3, 0, -1)
            ],
            temas_a_evitar=[
                TemaEvitar(tema="Promo directa", motivo="Repetido 3 veces", evidencia_media_ids=["POST-3"])
            ],
            hashtags_saturados=["#promo"],
            recomendaciones=[
                RecomendacionEditorial(
                    recomendacion="Variar a contenido educativo en REELS.",
                    tipo="formato",
                    evidencia=EvidenciaRecomendacion(
                        num_publicaciones=3,
                        metrica_usada="reach",
                        media_ids_referencia=["POST-3", "POST-2", "POST-1"],
                        detalle="Alcance creciente en los 3 posts.",
                    ),
                )
            ],
        )

        fake = FakeAnalyzer(analisis=analisis_mock)
        app = create_app(db_factory=lambda: self.db, analyzer=fake, incluir_imagenes=False)
        client = TestClient(app)

        payload = {
            "execution_id": "EXE-0001",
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
                    "data": {"nombre": "Café Demo"},
                }
            },
            "correction_payload": None,
        }

        r = client.post("/v1/memory/analyze", json=payload)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["status"], "completed")
        self.assertEqual(body["agent_id"], "AG-MEM")
        self.assertEqual(body["execution_id"], "EXE-0001")
        self.assertIn("output", body)
        self.assertIn("data", body)
        self.assertEqual(body["output"], body["data"])
        self.assertIn("data_sources", body)
        self.assertIn("warnings", body)
        self.assertNotIn("data_sources", body["output"])
        self.assertNotIn("warnings", body["output"])
        self.assertEqual(body["output"]["execution_id"], "EXE-0001")
        self.assertEqual(body["output"]["estado_evidencia"], "suficiente")
        self.assertEqual(body["output"]["total_publicaciones_analizadas"], 3)

    def test_invoke_endpoint_accepts_parsed_request_and_contexto_previo_inside_input(self):
        """Verifica que /v1/memory/analyze acepte parsed_request y contexto_previo dentro de input (Contrato v1.0)."""
        _insertar_post(
            self.db,
            media_id="POST-INP-1",
            fecha="2026-11-28T12:00:00+0000",
            formato="REELS",
            caption="Video de producto #demo",
            hashtags=["#demo"],
            metricas={"reach": 1200, "likes": 80, "total_interactions": 110},
        )
        analisis_mock = AnalisisEditorialLLM(
            estado_evidencia="sin evidencia suficiente",
            resumen_editorial="1 publicación en formato REELS.",
            historial_relevante=[
                PublicacionAnalizada(
                    media_id="POST-INP-1",
                    fecha="2026-11-28T12:00:00+0000",
                    tema="Demo de producto",
                    formato="REELS",
                    resumen_contenido="Video de producto.",
                    hashtags=["#demo"],
                    metricas_resumen="reach=1200, total_interactions=110",
                )
            ],
            temas_a_evitar=[],
            hashtags_saturados=[],
            recomendaciones=[],
        )
        fake = FakeAnalyzer(analisis=analisis_mock)
        app = create_app(db_factory=lambda: self.db, analyzer=fake, incluir_imagenes=False)
        client = TestClient(app)

        payload_v1 = {
            "execution_id": "EXE-V1-INPUT",
            "business_profile_id": "BP-001",
            "contract_version": "1.0",
            "iteration": 1,
            "input": {
                "texto_original": "Promoción navideña en tienda",
                "parsed_request": {
                    "intent": "promocionar",
                    "topic_or_item": "campaña navideña",
                    "period": "diciembre",
                    "business_profile_id": "BP-001",
                },
                "contexto_previo": {
                    "AG-CTX": {
                        "status": "completed",
                        "agent_id": "AG-CTX",
                        "output": {"nombre": "Tienda Demo"},
                    }
                },
                "correction_payload": {"nota": "Mantener tono cercano"},
            },
        }

        r = client.post("/v1/memory/analyze", json=payload_v1)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["status"], "completed")
        self.assertEqual(body["execution_id"], "EXE-V1-INPUT")
        self.assertEqual(fake.called_with_user_request, "Promoción navideña en tienda")
        self.assertEqual(fake.called_with_context_pack, payload_v1["input"]["contexto_previo"]["AG-CTX"])
        self.assertEqual(fake.called_with_correction_payload, {"nota": "Mantener tono cercano"})

    def test_invoke_endpoint_invalid_json_returns_error_contract(self):
        app = create_app(db_factory=lambda: self.db)
        client = TestClient(app)

        r = client.post("/v1/memory/analyze", json={"iteration": 1})  # falta execution_id
        self.assertEqual(r.status_code, 422)
        body = r.json()
        self.assertEqual(body["status"], "failed")
        self.assertIn("message", body)

    def test_invoke_endpoint_timeout_returns_504_error_contract(self):
        _insertar_post(self.db, "POST-1", "2026-11-01T12:00:00+0000", "FEED", "Post 1")
        fake = FakeAnalyzer(error=IGError("TIMEOUT", "Gemini no respondió a tiempo", retryable=True))
        app = create_app(db_factory=lambda: self.db, analyzer=fake, incluir_imagenes=False)
        client = TestClient(app)

        r = client.post("/v1/memory/analyze", json={"execution_id": "EXE-TIMEOUT"})
        self.assertEqual(r.status_code, 504)
        body = r.json()
        self.assertEqual(body["status"], "failed")
        self.assertIn("TIMEOUT", body["message"])

    def test_invoke_endpoint_matches_retail_content_factory_n8n_payload(self):
        """Verifica compatibilidad exacta con el nodo 'Invocar Agente (HTTP)' de AG-ORQ-Main.json."""
        _insertar_post(
            self.db,
            media_id="POST-RCF-1",
            fecha="2026-11-28T12:00:00+0000",
            formato="FEED",
            caption="Calzado deportivo en oferta #calzado",
            hashtags=["#calzado"],
            metricas={"reach": 900, "likes": 45, "total_interactions": 60},
        )
        analisis_mock = AnalisisEditorialLLM(
            estado_evidencia="sin evidencia suficiente",
            resumen_editorial="Solo 1 publicación reciente registrada.",
            historial_relevante=[
                PublicacionAnalizada(
                    media_id="POST-RCF-1",
                    fecha="2026-11-28T12:00:00+0000",
                    tema="Calzado deportivo",
                    formato="FEED",
                    resumen_contenido="Oferta de calzado deportivo.",
                    hashtags=["#calzado"],
                    metricas_resumen="reach=900, likes=45",
                )
            ],
            temas_a_evitar=[],
            hashtags_saturados=[],
            recomendaciones=[],
        )
        fake = FakeAnalyzer(analisis=analisis_mock)
        app = create_app(db_factory=lambda: self.db, analyzer=fake, incluir_imagenes=False)
        client = TestClient(app)

        # Payload exacto generado por AG-ORQ-Main.json (línea 271) + ORQ-IA-Parser-Guardrail.json
        n8n_payload = {
            "execution_id": "EXE-2026-0001",
            "business_profile_id": "BP-001",
            "contract_version": "1.0",
            "texto_original": "Crea una promo de fin de semana con 20% de descuento en calzado deportivo",
            "parsed_request": {
                "valido": True,
                "intencion": "crear_campana_promocional",
                "objetivo_comercial": "Promoción de fin de semana en calzado deportivo",
                "producto_o_categoria": "Calzado deportivo",
                "oferta_o_descuento": "20%",
                "vigencia": "Fin de semana",
                "canales_sugeridos": ["whatsapp", "instagram"],
                "tono": "comercial_persuasivo",
                "business_profile_id": "BP-001",
            },
        }

        r = client.post("/v1/memory/analyze", json=n8n_payload)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["status"], "completed")
        self.assertEqual(body["agent_id"], "AG-MEM")
        self.assertEqual(body["output"]["execution_id"], "EXE-2026-0001")
        self.assertEqual(body["data"]["execution_id"], "EXE-2026-0001")
        self.assertEqual(fake.called_with_user_request, n8n_payload["texto_original"])

    def test_health_endpoint_returns_503_when_db_unavailable(self):
        def broken_db():
            raise RuntimeError("sqlite locked")

        app = create_app(db_factory=broken_db)
        client = TestClient(app)

        r = client.get("/health")
        self.assertEqual(r.status_code, 503)
        body = r.json()
        self.assertEqual(body["status"], "failed")
        self.assertIn("Base de datos no disponible", body["message"])

    def test_invoke_endpoint_empty_db_returns_200_sin_evidencia(self):
        fake = FakeAnalyzer(error=AssertionError("No debe invocar al LLM sin publicaciones"))
        app = create_app(db_factory=lambda: self.db, analyzer=fake, incluir_imagenes=False)
        client = TestClient(app)

        r = client.post("/v1/memory/analyze", json={"execution_id": "EXE-EMPTY"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["status"], "completed")
        self.assertEqual(body["agent_id"], "AG-MEM")
        self.assertEqual(body["output"]["estado_evidencia"], "sin evidencia suficiente")
        self.assertEqual(body["output"]["total_publicaciones_analizadas"], 0)
        self.assertEqual(body["data"]["total_publicaciones_analizadas"], 0)
        self.assertIsInstance(body["data_sources"], list)
        self.assertIsInstance(body["warnings"], list)

    def test_invoke_endpoint_accepts_null_optional_fields_and_correction_payload(self):
        _insertar_post(self.db, "POST-CORR", "2026-11-28T12:00:00+0000", "FEED", "Post corr")
        analisis_mock = AnalisisEditorialLLM(
            estado_evidencia="sin evidencia suficiente",
            resumen_editorial="1 publicación.",
            historial_relevante=[
                PublicacionAnalizada(
                    media_id="POST-CORR",
                    fecha="2026-11-28T12:00:00+0000",
                    tema="General",
                    formato="FEED",
                    resumen_contenido="Post corr",
                    hashtags=[],
                    metricas_resumen="sin evidencia suficiente",
                )
            ],
            temas_a_evitar=[],
            hashtags_saturados=[],
            recomendaciones=[],
        )
        fake = FakeAnalyzer(analisis=analisis_mock)
        app = create_app(db_factory=lambda: self.db, analyzer=fake, incluir_imagenes=False)
        client = TestClient(app)

        payload = {
            "execution_id": "EXE-CORR-1",
            "iteration": None,
            "parsed_request": None,
            "contexto_previo": None,
            "correction_payload": {"observacion": "Evitar repetir tono promocional"},
        }
        r = client.post("/v1/memory/analyze", json=payload)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(fake.called_with_correction_payload, payload["correction_payload"])

    def test_invoke_endpoint_error_status_codes_400_500_422(self):
        _insertar_post(self.db, "POST-ERR", "2026-11-01T12:00:00+0000", "FEED", "Post err")

        # 400 INVALID_INPUT
        fake_400 = FakeAnalyzer(error=IGError("INVALID_INPUT", "Falta GEMINI_API_KEY"))
        client_400 = TestClient(create_app(db_factory=lambda: self.db, analyzer=fake_400, incluir_imagenes=False))
        r400 = client_400.post("/v1/memory/analyze", json={"execution_id": "EXE-400"})
        self.assertEqual(r400.status_code, 400)
        self.assertEqual(r400.json()["status"], "failed")

        # 500 LLM_ERROR
        fake_500 = FakeAnalyzer(error=IGError("LLM_ERROR", "Fallo en Gemini"))
        client_500 = TestClient(create_app(db_factory=lambda: self.db, analyzer=fake_500, incluir_imagenes=False))
        r500 = client_500.post("/v1/memory/analyze", json={"execution_id": "EXE-500"})
        self.assertEqual(r500.status_code, 500)
        self.assertEqual(r500.json()["status"], "failed")

        # 422 whitespace execution_id
        r422 = client_500.post("/v1/memory/analyze", json={"execution_id": "   "})
        self.assertEqual(r422.status_code, 422)
        self.assertEqual(r422.json()["status"], "failed")

    def test_register_post_publication_endpoint_inside_input_and_root(self):
        app = create_app(db_factory=lambda: self.db, incluir_imagenes=False)
        client = TestClient(app)

        # 1. Payload Contrato v1.0 con datos dentro de `input`
        payload_input = {
            "execution_id": "EXE-CLOSE-1",
            "business_profile_id": "BP-001",
            "contract_version": "1.0",
            "input": {
                "media_id": "18111111111111111",
                "permalink": "https://www.instagram.com/p/C111111/",
                "caption": "Promo publicada #oferta #verano",
                "formato": "FEED",
                "tema": "Promoción verano",
                "fecha": "2026-12-11T16:00:00+00:00",
            },
        }
        r1 = client.post("/v1/memory/register", json=payload_input)
        self.assertEqual(r1.status_code, 200)
        b1 = r1.json()
        self.assertEqual(b1["status"], "completed")
        self.assertEqual(b1["agent_id"], "AG-MEM")
        self.assertEqual(b1["execution_id"], "EXE-CLOSE-1")
        self.assertTrue(b1["output"]["registro_confirmado"])
        self.assertTrue(b1["data"]["registro_confirmado"])
        self.assertEqual(b1["output"]["media_id"], "18111111111111111")
        self.assertEqual(b1["output"]["permalink"], "https://www.instagram.com/p/C111111/")
        self.assertEqual(b1["data_sources"][0]["source"], "agmem.publicaciones")
        self.assertEqual(b1["warnings"], [])

        # 2. Payload plano en la raíz
        payload_root = {
            "execution_id": "EXE-CLOSE-2",
            "media_id": "18222222222222222",
            "permalink": "https://www.instagram.com/reel/C222222/",
            "caption": "Reel de lanzamiento #reel",
            "media_product_type": "REELS",
        }
        r2 = client.post("/v1/memory/register", json=payload_root)
        self.assertEqual(r2.status_code, 200)
        b2 = r2.json()
        self.assertEqual(b2["status"], "completed")
        self.assertTrue(b2["output"]["registro_confirmado"])
        self.assertEqual(b2["output"]["formato"], "REELS")

        # 3. Validación 422 si falta media_id
        r3 = client.post("/v1/memory/register", json={"execution_id": "EXE-CLOSE-ERR"})
        self.assertEqual(r3.status_code, 422)
        self.assertEqual(r3.json()["status"], "failed")


if __name__ == "__main__":
    unittest.main()
