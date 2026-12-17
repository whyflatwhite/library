from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app import metrics
from app.config import settings
from app.database import get_db

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check(response: Response, db: Session = Depends(get_db)):
    if not metrics.check_database(db):
        response.status_code = 503
        return {"status": "unavailable"}
    return {"status": "ok"}


@router.get("/version")
def version():
    return {"version": settings.app_version}
