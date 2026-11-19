import logging

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.schemas import HealthResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


@router.get("/health")
def health(request: Request) -> HealthResponse:
    try:
        with request.app.state.engine.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()
    except SQLAlchemyError as exc:
        logger.exception("SQLite health check failed")
        raise HTTPException(status_code=503, detail="Base de datos no disponible.") from exc

    return HealthResponse()
