import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import models  # noqa: F401  (importing registers the tables on Base)
from app.config import get_settings
from app.database import Base, engine
from app.migrations import add_missing_columns
from app.workflow.scheduler import make_scheduler
from app.routers import assist, auth, automation, chat, kb, notifications, tickets, users, workflow

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
)
logger = logging.getLogger("servicedesk")

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    weak_key = settings.secret_key.startswith("CHANGE_ME") or len(settings.secret_key) < 32
    if weak_key:
        if settings.environment != "development":
            raise RuntimeError("SECRET_KEY is missing or too weak. Set a strong value in .env.")
        logger.warning("SECRET_KEY is a placeholder. Fine for development only.")
    # Creates any missing tables. (A real deployment would use Alembic migrations.)
    Base.metadata.create_all(bind=engine)
    add_missing_columns(engine)
    scheduler = make_scheduler()  # None when automation or the scheduler is turned off
    if scheduler:
        scheduler.start()
    try:
        yield
    finally:
        if scheduler:
            scheduler.stop()


app = FastAPI(
    title=settings.app_name,
    description="AI-powered IT service desk automation (RAG, ticketing, agent assist).",
    version="0.7.0",
    lifespan=lifespan,
)

# The React dev server runs on a different port, so the browser needs CORS permission.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(tickets.router)
app.include_router(kb.router)
app.include_router(chat.router)
app.include_router(assist.router)
app.include_router(workflow.router)
app.include_router(automation.router)
app.include_router(notifications.router)


@app.exception_handler(Exception)
async def unhandled_exception(request: Request, exc: Exception):
    """Log the real error server-side; never leak internals to the client."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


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
