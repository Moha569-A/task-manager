"""
TaskFlow API — application entry point.

Wires together the database, routers (auth / tasks / dashboard), demo-data
seeding and static serving of the frontend SPA from /frontend.
"""
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .database import Base, SessionLocal, engine
from .routers import auth, dashboard, tasks
from .security import APP_ENV
from .seed import seed_if_empty, should_seed_demo

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("taskflow")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create tables & seed demo data on startup (demo seed skipped in
    # production unless TASKFLOW_SEED_DEMO=1 — see seed.should_seed_demo).
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if should_seed_demo():
            seed_if_empty(db)
        else:
            logger.info("Production env — demo seed skipped (set TASKFLOW_SEED_DEMO=1 to force)")
    finally:
        db.close()
    logger.info("API ready — docs at /docs")
    yield


def _docs_urls(env: str) -> dict:
    """Hide Swagger/ReDoc/OpenAPI in production (L7): don't advertise the
    full API surface to unauthenticated visitors. Dev keeps interactive docs.
    Returns kwargs for FastAPI(); unit-tested directly."""
    if env == "production":
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {}


app = FastAPI(
    title="TaskFlow API",
    description="A SaaS-style task management backend: JWT auth, task CRUD, dashboard analytics.",
    version="1.0.0",
    lifespan=lifespan,
    **_docs_urls(APP_ENV),
)

# CORS. The SPA is served same-origin, so no CORS is needed by default.
# To let a separately hosted frontend call the API, set e.g.
#   TASKFLOW_CORS_ORIGINS="https://app.example.com"   (comma-separated, or * )
_cors_origins = [o.strip() for o in os.environ.get("TASKFLOW_CORS_ORIGINS", "").split(",") if o.strip()]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

# API routes (registered BEFORE the static catch-all mount).
app.include_router(auth.router)
app.include_router(tasks.router)
app.include_router(dashboard.router)


@app.get("/api/health", tags=["meta"])
def health():
    return {"status": "ok", "service": "taskflow-api", "version": app.version}


# Security headers. The SPA already carries a CSP <meta> tag, but browsers
# IGNORE `frame-ancestors` (and report-uri/sandbox) when delivered via meta —
# clickjacking protection only exists when the policy arrives as an HTTP
# header. Sent for every non-API, non-docs response; /docs and /redoc are
# excluded because Swagger UI loads its scripts from a CDN.
_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; "
    "base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
)
_CSP_EXEMPT_PREFIXES = ("/api", "/docs", "/redoc", "/openapi.json")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    if not request.url.path.startswith(_CSP_EXEMPT_PREFIXES):
        response.headers.setdefault("Content-Security-Policy", _CSP)
    return response


# Serve the SPA. Hash-based routing means plain static serving is enough.
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
