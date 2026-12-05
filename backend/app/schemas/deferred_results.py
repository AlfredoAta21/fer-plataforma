from datetime import datetime
from enum import IntEnum
from typing import Literal

from pydantic import BaseModel

Tool = Literal["pyfeat", "emotiefflib"]
Mode = Literal["literal", "homologated"]
Agreement = Literal["match", "difference", "not_comparable"]
Outcome = Literal["ok", "no_face", "multiple_faces", "error", "pending"]


class PageSize(IntEnum):
    small = 10
    medium = 25
    large = 50


class SessionOption(BaseModel):
    session_id: int
    source: str
    started_at: datetime
    capture_status: str
    stored: int
    run_count: int
    processing_status: str | None


class RunOption(BaseModel):
    run_id: int
    status: str
    created_at: datetime


class ResultsSummary(BaseModel):
    session_id: int
    run_id: int
    status: str
    opportunities: int | None
    stored: int
    skipped: int | None
    gaps: int
    omitted_sequences: list[int]
    selected: int
    terminal_results: int
    terminal_pairs: int
    processed_pairs: int
    usable_predictions: int
    usable_pairs: int
    errors: int
    labels: dict[Tool, list[str]]


class ToolCell(BaseModel):
    status: Outcome
    emotion: str | None


class FrameRow(BaseModel):
    frame_id: str
    sequence: int
    relative_ms: float
    time_origin: Literal["presentation", "first_frame"]
    agreement: Agreement
    tools: dict[Tool, ToolCell]


class FramePage(BaseModel):
    total: int
    page: int
    page_size: int
    mode: Mode
    frames: list[FrameRow]


class ToolDetail(ToolCell):
    selected_score: float | None
    scores: dict[str, float] | None
    score_type: Literal["softmax", "logits"]
    face_count: int | None
    regions: list[dict] | None
    inference_ms: float | None
    library_version: str | None
    model: str | None
    identity_confirmed: bool
    error_kind: str | None


class FrameDetail(FrameRow):
    captured_at: datetime
    width: int
    height: int
    integrity: Literal["verified", "partially_verified", "not_confirmed", "integrity_error"]
    tools: dict[Tool, ToolDetail]


class InferenceStats(BaseModel):
    count: int
    mean: float
    median: float
    p95: float
    min: float
    max: float


class PerformanceRow(BaseModel):
    processed: int
    usable: int
    no_face: int
    multiple_faces: int
    errors: int
    inference_ms: InferenceStats | None
    stage_ms: float | None
    frames_per_second: float | None
