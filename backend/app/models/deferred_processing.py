from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, ForeignKeyConstraint, UniqueConstraint
from sqlmodel import Field, SQLModel

from backend.app.models import utc_now
from backend.app.models.deferred import DEFERRED_TABLE


class ProcessingRun(SQLModel, table=True):
    __tablename__ = "processing_run"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'running', 'completed', 'interrupted', 'completed_with_errors')"),
        DEFERRED_TABLE,
    )

    id: int | None = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="deferred_capture.session_id", index=True)
    source: str
    status: str = "pending"
    manifest_sha256: str
    provenance: dict = Field(sa_type=JSON)
    stages: list[dict] = Field(default_factory=list, sa_type=JSON)
    retry_plan: list[dict] | None = Field(default=None, sa_type=JSON)
    created_at: datetime = Field(default_factory=utc_now)
    started_at: datetime | None = None
    ended_at: datetime | None = None
    elapsed_ms: float = 0
    last_error: str | None = None


class ProcessingInput(SQLModel, table=True):
    __tablename__ = "processing_input"
    __table_args__ = (UniqueConstraint("run_id", "sequence"), DEFERRED_TABLE)

    run_id: int = Field(primary_key=True, foreign_key="processing_run.id")
    frame_id: str = Field(primary_key=True, foreign_key="deferred_frame.id")
    sequence: int
    captured_at: str
    sha256: str
    relative_path: str
    width: int
    height: int
    size_bytes: int


class ProcessingResult(SQLModel, table=True):
    __tablename__ = "processing_result"
    __table_args__ = (
        ForeignKeyConstraint(["run_id", "frame_id"], ["processing_input.run_id", "processing_input.frame_id"]),
        CheckConstraint("tool IN ('pyfeat', 'emotiefflib')"),
        DEFERRED_TABLE,
    )

    run_id: int = Field(primary_key=True)
    frame_id: str = Field(primary_key=True)
    tool: str = Field(primary_key=True)
    latest_attempt: int


class ProcessingAttempt(SQLModel, table=True):
    __tablename__ = "processing_attempt"
    __table_args__ = (
        ForeignKeyConstraint(["run_id", "frame_id", "tool"],
                             ["processing_result.run_id", "processing_result.frame_id", "processing_result.tool"]),
        CheckConstraint("status IN ('ok', 'no_face', 'multiple_faces', 'error')"),
        DEFERRED_TABLE,
    )

    run_id: int = Field(primary_key=True)
    frame_id: str = Field(primary_key=True)
    tool: str = Field(primary_key=True)
    attempt: int = Field(primary_key=True)
    status: str
    confirmed_sha256: str | None = None
    confirmed_captured_at: str | None = None
    face_count: int | None = None
    regions: list[dict] | None = Field(default=None, sa_type=JSON)
    predicted_emotion: str | None = None
    original_scores: dict | None = Field(default=None, sa_type=JSON)
    input_transforms: list[str] | None = Field(default=None, sa_type=JSON)
    timings: dict = Field(sa_type=JSON)
    processed_at: datetime = Field(default_factory=utc_now)
    error_kind: str | None = None
    error_detail: str | None = None
