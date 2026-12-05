from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, Column, String, UniqueConstraint
from sqlmodel import Field, SQLModel

DEFERRED_TABLE = {"info": {"deferred_diagnostic": True}}


class DeferredCapture(SQLModel, table=True):
    __tablename__ = "deferred_capture"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'finished', 'interrupted')", name="deferred_capture_status"),
        DEFERRED_TABLE,
    )

    session_id: int = Field(primary_key=True, foreign_key="study_session.id")
    status: str = "open"
    source: str = Field(default="synthetic", sa_column=Column(
        String(9), CheckConstraint("source IN ('synthetic', 'webcam')"), nullable=False, server_default="synthetic",
    ))
    client_counts: dict | None = Field(default=None, sa_type=JSON)


class DeferredFrame(SQLModel, table=True):
    __tablename__ = "deferred_frame"
    __table_args__ = (
        UniqueConstraint("session_id", "sequence"),
        CheckConstraint("storage_status = 'stored'", name="deferred_storage_status"),
        CheckConstraint("processing_status = 'pending'", name="deferred_processing_status"),
        DEFERRED_TABLE,
    )

    id: str = Field(primary_key=True, max_length=36)
    session_id: int = Field(foreign_key="deferred_capture.session_id")
    presentation_id: int | None = Field(default=None, foreign_key="presentation.id")
    sequence: int
    captured_at: datetime
    stimulus_ms: float | None = None
    sample_interval_ms: int = 1000
    observed_interval_ms: float | None = None
    relative_path: str = Field(unique=True)
    sha256: str = Field(max_length=64)
    width: int
    height: int
    size_bytes: int
    storage_ms: float
    storage_status: str = "stored"
    processing_status: str = "pending"
