"""FastAPI application factory.

Run with: ``scholar serve`` (or ``uvicorn scholarai.api.app:app --reload``).
"""

from __future__ import annotations

from pathlib import Path

from contextlib import asynccontextmanager

import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

from scholarai.storage import init_db, get_session
from scholarai.api.plugin_catalog import PLUGIN_CATALOG
from scholarai.storage.models import PluginState


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    from scholarai.api.prompt_service import seed_prompts
    seed_prompts()

    # Seed plugin states for any new plugins
    session = get_session()
    try:
        for entry in PLUGIN_CATALOG:
            existing = session.get(PluginState, entry["id"])
            if existing is None:
                session.add(PluginState(
                    plugin_id=entry["id"],
                    installed=entry["default_installed"],
                    enabled=entry["default_installed"],
                ))
        session.commit()
    finally:
        session.close()
    from scholarai.api.worker_pool import start_pool, stop_pool
    from scholarai.api.routers.documents import register_document_job_handlers
    from scholarai.api import job_service
    from scholarai.config import get_settings
    register_document_job_handlers()
    start_pool(get_settings().ingest.max_concurrent)
    recovered = job_service.recover_interrupted_jobs()
    if recovered:
        logger.info("Recovered %d interrupted background job(s) from DB", recovered)
    
    import asyncio
    from scholarai.api.rag_service import warmup_embedding_cache
    from scholarai.services.backup_service import start_backup_scheduler

    bg_tasks = [
        asyncio.create_task(warmup_embedding_cache()),
        asyncio.create_task(start_backup_scheduler()),
    ]

    yield
    for task in bg_tasks:
        task.cancel()
    await asyncio.gather(*bg_tasks, return_exceptions=True)
    job_service.cancel_pending_retries()
    stop_pool()


def create_app() -> FastAPI:
    app = FastAPI(
        title="ScholarAI API",
        version="0.1.0",
        description="HTTP API over the local-first RAG study assistant.",
        lifespan=lifespan,
    )

    import os
    _cors_origins = os.environ.get("CORS_ORIGINS", "")
    if _cors_origins:
        origins = [o.strip() for o in _cors_origins.split(",") if o.strip()]
    else:
        origins = [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    from scholarai.api.routers import (
        ask,
        backup,
        consistency,
        courses,
        dashboard,
        dependency,
        differences,
        documents,
        exam,
        export,
        jobs,
        knowledge,
        learning_path,
        library,
        notebooks,
        onboarding,
        plugin_manager,
        plugins,
        prompt_enhancer,
        prompts,
        pyq,
        reading,
        search,
        settings,
        study,
        teach,
        trace,
        trash,
        whiteboards,
    )
    from scholarai.api import notebook_service
    from scholarai.config import get_settings

    _core_modules = (
        ask,
        backup,
        consistency,
        courses,
        dashboard,
        dependency,
        differences,
        documents,
        exam,
        export,
        jobs,
        knowledge,
        learning_path,
        library,
        notebooks,
        onboarding,
        plugin_manager,
        plugins,
        prompt_enhancer,
        prompts,
        pyq,
        reading,
        search,
        settings,
        study,
        teach,
        trace,
        trash,
        whiteboards,
        notebook_service,
    )
    for module in _core_modules:
        app.include_router(module.router)

    from scholarai.api.routers import providers, routing, usage
    for module in (providers, routing, usage):
        app.include_router(module.router)

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception):
        logger.exception("Unhandled exception at %s", request.url.path)
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"},
        )

    @app.get("/api/health", tags=["health"])
    async def health() -> dict:
        import httpx
        from scholarai.config import get_settings
        settings = get_settings()
        
        # Use UI settings for useOllamaProxy if available, otherwise use TOML config
        from scholarai.api.routers.settings import _load as load_settings
        ui = load_settings()
        use_proxy = ui.get("useOllamaProxy", settings.ollama.use_proxy)
        
        # Use proxy URL if enabled, otherwise use configured Ollama URL
        ollama_base_url = settings.ollama.proxy_url if use_proxy else settings.ollama.base_url
        
        # Check Ollama reachability
        ollama_reachable = False
        models = []
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                resp = await client.get(f"{ollama_base_url}/api/tags")
                if resp.status_code == 200:
                    ollama_reachable = True
                    data = resp.json()
                    models = [m.get("name") for m in data.get("models", [])]
        except Exception as exc:
            logger.debug("Ollama health check failed: %s", exc)

        # Get embedding model from UI settings if proxy is enabled
        if use_proxy:
            # Use first embedding model from proxy if available
            embed_models = [m for m in models if "embed" in m.lower()]
            embed_model = embed_models[0] if embed_models else settings.models.embedding
        else:
            embed_model = settings.models.embedding
        embed_available = any(m == embed_model or m.startswith(embed_model + ":") for m in models)

        return {
            "status": "ok",
            "ollama_reachable": ollama_reachable,
            "embed_available": embed_available,
            "embed_model": embed_model,
        }

    @app.api_route(
        "/api/{path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
        include_in_schema=False,
    )
    async def api_not_found(path: str):
        raise HTTPException(status_code=404, detail=f"Not found: /api/{path}")

    import sys

    if getattr(sys, "frozen", False):
        frontend_dist = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "frontend" / "dist"
    else:
        frontend_dist = Path(__file__).parent.parent.parent / "frontend" / "dist"
    if frontend_dist.exists():
        @app.middleware("http")
        async def _no_cache_html(request: Request, call_next):
            response = await call_next(request)
            content_type = response.headers.get("content-type", "")
            if content_type.startswith("text/html"):
                response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            return response

        app.frontend("/", directory=str(frontend_dist))

    return app


app = create_app()
