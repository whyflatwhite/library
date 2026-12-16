import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app import crud, models, schemas
from app.auth import get_current_user
from app.database import get_db

logger = logging.getLogger("library.auth")
router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=schemas.UserOut, status_code=201)
def register(data: schemas.UserCreate, db: Session = Depends(get_db)):
    try:
        user = crud.create_user(db, data)
    except crud.DomainError as e:
        raise HTTPException(status_code=400, detail=str(e))
    logger.info(
        "Пользователь зарегистрирован",
        extra={"event": "user_registered", "user_id": user.id},
    )
    return user


@router.post("/login", response_model=schemas.TokenResponse)
def login(data: schemas.LoginRequest, db: Session = Depends(get_db)):
    user = crud.authenticate_user(db, data.username, data.password)
    if user is None:
        logger.warning(
            "Неудачная попытка входа",
            extra={"event": "login_failed", "username": data.username},
        )
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")
    token = crud.create_session(db, user.id)
    logger.info("Вход выполнен", extra={"event": "login_ok", "user_id": user.id})
    return schemas.TokenResponse(access_token=token)


@router.get("/me", response_model=schemas.UserOut)
def me(current_user: models.User = Depends(get_current_user)):
    return current_user
