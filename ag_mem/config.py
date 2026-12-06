"""Configuración central de AG-MEM. Todo sale de variables de entorno (o de un .env local)."""
import os

try:                                    # opcional: pip install python-dotenv
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

GRAPH = "https://graph.facebook.com"
VERSION = os.getenv("IG_GRAPH_VERSION", "v25.0")
DB_PATH = os.getenv("AGMEM_DB", "agmem.db")
IMG_DIR = os.getenv("AGMEM_IMG_DIR", "imagenes")

# Incluye la imagen: media_url (foto), thumbnail_url (portada de video) y children (carruseles).
MEDIA_FIELDS = (
    "id,caption,media_type,media_product_type,permalink,timestamp,"
    "like_count,comments_count,media_url,thumbnail_url,"
    "children{id,media_type,media_url,thumbnail_url}"
)

# Confirma estos nombres contra la referencia de Instagram Media Insights de tu versión.
INSIGHT_METRICS = ["reach", "views", "likes", "comments", "saved", "shares",
                   "total_interactions"]

# Códigos de error de Graph que conviene reintentar (límite de tasa / fallo temporal).
RETRYABLE_IG_CODES = {1, 2, 4, 17, 32, 341, 613}

# Configuración del agente de IA (Gemini API vía google-genai).
# SLA de AG-ORQ: < 30 000 ms (se usa 22 s por defecto para dejar margen al procesamiento).
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
DEFAULT_POST_LIMIT = int(os.getenv("AGMEM_POST_LIMIT", "5"))
MIN_POSTS_FOR_RECOMMENDATIONS = int(os.getenv("AGMEM_MIN_POSTS", "3"))
LLM_TIMEOUT_SECONDS = int(os.getenv("AGMEM_LLM_TIMEOUT", "22"))
CONTRACT_VERSION = "1.0"
AGENT_ID = "AG-MEM"
NEXT_AGENT_ID = "AG-EST"

# Configuración del servidor HTTP (FastAPI / Uvicorn).
API_HOST = os.getenv("AGMEM_HOST", "0.0.0.0")
API_PORT = int(os.getenv("AGMEM_PORT", "8000"))
