from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import admin, auth, health, pages, public, payments
from app.core.boundary import SecurityBoundary
from app.core.config import Settings
from app.core.http import install_http_handlers
from app.db.database import Database, ROOT
from app.services.yookassa import YooKassa
from app.services.gigachat import GigaChat
from app.services.scheduler import Scheduler


def create_app(settings=None) -> FastAPI:
    configured = (settings or Settings.from_env()).validate()

    @asynccontextmanager
    async def lifespan(application):
        database = Database(configured)
        try:
            database.initialize()
        except Exception:
            database.close()
            raise RuntimeError("DATABASE_STARTUP_FAILED; inspect configuration and migration state privately") from None
        application.state.database = database
        scheduler = Scheduler(database, application.state.gigachat, application.state.yookassa)
        scheduler.start()
        try:
            yield
        finally:
            scheduler.close()
            database.close()

    application = FastAPI(title=configured.service_name, debug=False, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    application.state.settings = configured
    application.state.yookassa = YooKassa(configured)
    application.state.gigachat = GigaChat(configured)
    install_http_handlers(application)
    for router in (health.router, auth.router, public.router, admin.router, pages.router, payments.router):
        application.include_router(router)
    application.mount("/assets", StaticFiles(directory=ROOT / "frontend/dist/assets"), name="assets")
    application.add_middleware(SecurityBoundary, settings=configured)
    return application
