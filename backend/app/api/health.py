import logging

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.schemas import HealthResponse
from backend.app.schemas.capture import WorkerReadiness

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


@router.get("/workers", response_model=list[WorkerReadiness])
def worker_states(request: Request) -> list[dict]:
    return request.app.state.coordinator.snapshot()


@router.get("/health")
def health(request: Request) -> HealthResponse:
    try:
        with request.app.state.engine.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()
    except SQLAlchemyError as exc:
        logger.exception("SQLite health check failed")
        raise HTTPException(status_code=503, detail="Base de datos no disponible.") from exc

    return HealthResponse()
