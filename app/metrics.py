import logging

from prometheus_client import Counter, Gauge, Histogram
from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger("library.metrics")

LOAN_OPERATIONS_LIST = ("issued", "returned", "renewed")

HTTP_REQUESTS = Counter(
    "library_http_requests_total",
    "Количество HTTP-запросов",
    ["method", "route", "status"],
)
HTTP_DURATION = Histogram(
    "library_http_request_duration_seconds",
    "Время обработки HTTP-запроса в секундах",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
HTTP_IN_PROGRESS = Gauge(
    "library_http_requests_in_progress",
    "Количество запросов, которые обрабатываются прямо сейчас",
)
DATABASE_UP = Gauge(
    "library_database_up",
    "Отвечает ли база данных: 1 - да, 0 - нет",
)
APP_INFO = Gauge(
    "library_app_info",
    "Версия и окружение работающего приложения (значение всегда 1)",
    ["version", "environment"],
)
LOAN_OPERATIONS = Counter(
    "library_loan_operations_total",
    "Операции с выдачами книг: выдача, возврат, продление",
    ["operation"],
)

for _operation in LOAN_OPERATIONS_LIST:
    LOAN_OPERATIONS.labels(_operation)


def set_app_info(version: str, environment: str) -> None:
    APP_INFO.labels(version, environment).set(1)


def record_loan_operation(operation: str) -> None:
    LOAN_OPERATIONS.labels(operation).inc()


def check_database(db: Session) -> bool:
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        DATABASE_UP.set(0)
        logger.error(
            "База данных недоступна",
            extra={"event": "database_unavailable", "error": type(exc).__name__},
        )
        return False
    DATABASE_UP.set(1)
    return True
