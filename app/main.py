import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app import metrics
from app.config import settings
from app.logging_config import configure_logging, request_id_var
from app.middleware import ObservabilityMiddleware
from app.routers import (
    auth,
    authors,
    books,
    branches,
    copies,
    faculties,
    health,
    loans,
    prometheus,
    reports,
)

configure_logging(settings.log_level)
logger = logging.getLogger("library")
metrics.set_app_info(settings.app_version, settings.app_env)
logger.info(
    "Приложение запущено",
    extra={"event": "startup", "version": settings.app_version, "environment": settings.app_env},
)
app = FastAPI(title="Library API", version="0.1.0")
app.add_middleware(ObservabilityMiddleware)
app.include_router(health.router)
app.include_router(prometheus.router)
app.include_router(auth.router)
app.include_router(authors.router)
app.include_router(faculties.router)
app.include_router(branches.router)
app.include_router(books.router)
app.include_router(copies.router)
app.include_router(loans.router)
app.include_router(reports.router)
app.mount("/static", StaticFiles(directory="static", html=True), name="static")


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception(
        "Необработанная ошибка при обработке запроса %s",
        request.url.path,
        extra={"event": "unhandled_error", "method": request.method, "path": request.url.path},
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Внутренняя ошибка сервера"},
        headers={"X-Request-ID": request_id_var.get()},
    )


@app.get("/")
def root():
    return {"service": "library-api", "version": "0.1.0", "docs": "/docs"}
