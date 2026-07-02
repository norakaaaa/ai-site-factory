"""FastAPI entrypoint. Builds the Container, starts the worker pool, and serves the API."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import router
from app.config import get_settings
from app.service import Container

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    container = await Container.build(settings)
    app.state.container = container
    container.workers.start()
    logging.getLogger("main").info(
        "pipeline up: text=%s image=%s workers=%d",
        settings.text_provider, settings.image_provider, settings.worker_concurrency,
    )
    try:
        yield
    finally:
        await container.aclose()


app = FastAPI(title="ai-site-factory pipeline", version="0.1.0", lifespan=lifespan)
app.include_router(router)


@app.get("/")
async def index() -> dict[str, str]:
    return {"service": "ai-site-factory pipeline", "docs": "/docs"}
