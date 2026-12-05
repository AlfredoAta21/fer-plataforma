from contextlib import contextmanager
from ipaddress import ip_address
from pathlib import Path
from string import Template
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy import inspect
from sqlalchemy.exc import OperationalError
from sqlmodel import Session

from backend.app.database.deferred_processing import PROCESSING_TABLES, open_readonly
from backend.app.models.deferred import DeferredCapture
from backend.app.models.deferred_processing import ProcessingRun
from backend.app.schemas.deferred_results import (
    Agreement, FrameDetail, FramePage, Mode, Outcome, PageSize, PerformanceRow, ResultsSummary, RunOption,
    SessionOption, Tool,
)
from backend.app.services import deferred_results as results

PAGE = Path(__file__).resolve().parents[1] / "diagnostics"
BRAND = PAGE.parents[2] / "frontend" / "public" / "estudio-fer"
ASSETS = {name: PAGE / name for name in ("resultados.css", "resultados.js")}
ASSETS.update({name: BRAND / name for name in ("logo-fer.svg", "Inter-400.ttf", "Inter-600.ttf", "Inter-700.ttf")})
HEADERS = {
    "Cache-Control": "no-store",
    "Permissions-Policy": "camera=(), microphone=()",
    "Content-Security-Policy": "default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff",
}


def require_loopback(request: Request, response: Response) -> None:
    host = request.url.hostname
    try:
        local = request.client is not None and ip_address(request.client.host).is_loopback
    except ValueError:
        local = False
    if not local or host not in ("localhost", "127.0.0.1", "::1"):
        raise HTTPException(403, "La consulta solo está disponible en el equipo local.", headers=HEADERS)
    response.headers.update(HEADERS)


router = APIRouter(dependencies=[Depends(require_loopback)])
API = "/api/deferred/results"


@contextmanager
def read_db(database: Path):
    engine = open_readonly(database)
    try:
        with Session(engine) as db:
            db.connection().exec_driver_sql("BEGIN")
            yield db
    except OperationalError as exc:
        raise HTTPException(503, "La base local de resultados no está disponible.", headers=HEADERS) from exc
    finally:
        engine.dispose()


def results_database(request: Request) -> Path:
    return request.app.state.results_database


ResultsDB = Annotated[Path, Depends(results_database)]


def has_runs(db: Session) -> bool:
    return {table.name for table in PROCESSING_TABLES} <= set(inspect(db.connection()).get_table_names())


def require_run(db: Session, run_id: int) -> ProcessingRun:
    run = db.get(ProcessingRun, run_id) if has_runs(db) else None
    if run is None:
        raise HTTPException(404, "La ejecución no existe.", headers=HEADERS)
    return run


@router.get("/resultados", include_in_schema=False)
def results_page(request: Request):
    if getattr(request.app.state, "experimental_results", False):
        url, label = "http://127.0.0.1:5173/", "Plataforma experimental"
    else:
        url, label = "/", "Diagnóstico de captura"
    page = Template((PAGE / "resultados.html").read_text(encoding="utf-8"))
    return HTMLResponse(page.substitute(home_url=url, home_label=label), headers=HEADERS)


@router.get("/resultados/recursos/{asset}", include_in_schema=False)
def results_asset(asset: str):
    if asset not in ASSETS:
        raise HTTPException(404, "Recurso no disponible.", headers=HEADERS)
    return FileResponse(ASSETS[asset], headers=HEADERS)


@router.get(API + "/sessions", response_model=list[SessionOption])
def list_sessions(database: ResultsDB):
    with read_db(database) as db:
        return results.sessions(db, has_runs(db))


@router.get(API + "/sessions/{session_id}/runs", response_model=list[RunOption])
def list_runs(session_id: int, database: ResultsDB):
    with read_db(database) as db:
        if db.get(DeferredCapture, session_id) is None:
            raise HTTPException(404, "La sesión no existe.", headers=HEADERS)
        return results.runs_for_session(db, session_id) if has_runs(db) else []


@router.get(API + "/runs/{run_id}/summary", response_model=ResultsSummary)
def run_summary(run_id: int, database: ResultsDB):
    with read_db(database) as db:
        return results.overview(db, require_run(db, run_id))


@router.get(API + "/runs/{run_id}/frames", response_model=FramePage)
def run_frames(run_id: int, database: ResultsDB, mode: Mode = "literal", agreement: Agreement | None = None,
               pyfeat: Annotated[str | None, Query(min_length=1, max_length=40)] = None,
               emotiefflib: Annotated[str | None, Query(min_length=1, max_length=40)] = None,
               status: Outcome | None = None,
               sequence: Annotated[int | None, Query(ge=1, le=2_147_483_647)] = None,
               page: Annotated[int, Query(ge=1, le=214_748_364)] = 1, page_size: PageSize = PageSize.medium):
    with read_db(database) as db:
        return results.rows_page(db, require_run(db, run_id), mode, agreement, (pyfeat, emotiefflib), status,
                                 sequence, page, int(page_size))


@router.get(API + "/runs/{run_id}/frames/{frame_id}", response_model=FrameDetail)
def frame_detail(run_id: int, frame_id: UUID, database: ResultsDB, mode: Mode = "literal"):
    with read_db(database) as db:
        detail = results.detail_for_frame(db, require_run(db, run_id), str(frame_id), mode)
    if detail is None:
        raise HTTPException(404, "El fotograma no pertenece a esta ejecución.", headers=HEADERS)
    return detail


@router.get(API + "/runs/{run_id}/performance", response_model=dict[Tool, PerformanceRow])
def performance(run_id: int, database: ResultsDB):
    with read_db(database) as db:
        return results.performance(db, require_run(db, run_id))
