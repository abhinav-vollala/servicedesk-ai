import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
)
logger = logging.getLogger("servicedesk")

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    description="AI-powered IT service desk automation (RAG, ticketing, agent assist).",
    version="0.1.0",
)

# The React dev server runs on a different port, so the browser needs CORS permission.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health", tags=["system"])
def health() -> dict:
    """Liveness check. Reports which AI mode is configured (not whether IBM works)."""
    return {
        "status": "ok",
        "app": settings.app_name,
        "environment": settings.environment,
        "ai_mode": settings.ai_mode,
        "ibm_credentials_present": {
            "watsonx_ai": settings.watsonx_ai_configured,
            "watsonx_assistant": settings.watsonx_assistant_configured,
            "watsonx_orchestrate": settings.watsonx_orchestrate_configured,
        },
    }
