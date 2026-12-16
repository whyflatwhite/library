import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app import crud, metrics, schemas
from app.database import get_db
from app.models import LOAN_RENEW_DAYS_DEFAULT, LOAN_RENEW_DAYS_MAX

logger = logging.getLogger("library.loans")
router = APIRouter(prefix="/loans", tags=["loans"])


@router.post("", response_model=schemas.LoanOut, status_code=201)
def issue_copy(data: schemas.LoanCreate, db: Session = Depends(get_db)):
    try:
        loan = crud.issue_copy(db, data)
    except crud.DomainError as e:
        raise HTTPException(status_code=400, detail=str(e))
    metrics.record_loan_operation("issued")
    logger.info(
        "Экземпляр выдан",
        extra={"event": "loan_issued", "loan_id": loan.id, "copy_id": loan.copy_id},
    )
    return loan


@router.post("/{loan_id}/return", response_model=schemas.LoanOut)
def return_copy(loan_id: int, db: Session = Depends(get_db)):
    try:
        loan = crud.return_copy(db, loan_id)
    except crud.DomainError as e:
        raise HTTPException(status_code=400, detail=str(e))
    metrics.record_loan_operation("returned")
    logger.info("Экземпляр возвращен", extra={"event": "loan_returned", "loan_id": loan.id})
    return loan


@router.post("/{loan_id}/renew", response_model=schemas.LoanOut)
def renew_loan(
    loan_id: int,
    days: int = Query(default=LOAN_RENEW_DAYS_DEFAULT, ge=1, le=LOAN_RENEW_DAYS_MAX),
    db: Session = Depends(get_db),
):
    try:
        loan = crud.renew_loan(db, loan_id, days)
    except crud.DomainError as e:
        raise HTTPException(status_code=400, detail=str(e))
    metrics.record_loan_operation("renewed")
    logger.info(
        "Срок выдачи продлен",
        extra={"event": "loan_renewed", "loan_id": loan.id, "days": days},
    )
    return loan


@router.get("", response_model=list[schemas.LoanOut])
def list_loans(active_only: bool = False, db: Session = Depends(get_db)):
    return crud.list_loans(db, active_only=active_only)
