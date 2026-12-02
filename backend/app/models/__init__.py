from datetime import datetime, timezone

from sqlalchemy import JSON, CheckConstraint, UniqueConstraint
from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Participant(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    code: str = Field(unique=True, max_length=64)
    created_at: datetime = Field(default_factory=utc_now)


class ParticipantCodeSequence(SQLModel, table=True):
    __tablename__ = "participant_code_sequence"

    id: int = Field(default=1, primary_key=True)
    last_number: str


class StudyInvitation(SQLModel, table=True):
    __tablename__ = "study_invitation"

    registration_id: str = Field(primary_key=True, max_length=36)
    participant_id: int = Field(foreign_key="participant.id")


class StudySession(SQLModel, table=True):
    __tablename__ = "study_session"

    id: int | None = Field(default=None, primary_key=True)
    participant_id: int = Field(foreign_key="participant.id", index=True)
    started_at: datetime = Field(default_factory=utc_now)
    consented_at: datetime | None = None
    ended_at: datetime | None = None
    consent_version: str | None = None
    registration_id: str | None = Field(default=None, max_length=36, index=True, unique=True)
    age: int | None = None
    gender: str | None = None
    skipped_samples: int = 0
    unconfirmed_samples: int = 0
    selected_samples: int | None = None
    sent_samples: int | None = None
    received_samples: int | None = None
    complete_pairs: int | None = None


class Stimulus(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    code: str = Field(unique=True, max_length=64)
    title: str = Field(max_length=200)
    local_path: str


class Presentation(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("session_id", "sequence"),)

    id: int | None = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="study_session.id", index=True)
    stimulus_id: int = Field(foreign_key="stimulus.id")
    sequence: int
    started_at: datetime = Field(default_factory=utc_now)


class Frame(SQLModel, table=True):
    __table_args__ = (
        CheckConstraint("length(sha256) = 64", name="frame_sha256_length"),
        CheckConstraint("status IN ('processing', 'complete', 'error', 'dropped_busy')", name="frame_status"),
    )

    id: str = Field(primary_key=True, max_length=36)
    session_id: int = Field(foreign_key="study_session.id", index=True)
    presentation_id: int | None = Field(default=None, foreign_key="presentation.id", index=True)
    captured_at: datetime
    sha256: str = Field(max_length=64)
    width: int | None = None
    height: int | None = None
    status: str = "processing"
    capture_ms: float | None = None
    receive_ms: float | None = None
    sample_interval_ms: int | None = None


class Prediction(SQLModel, table=True):
    __table_args__ = (
        UniqueConstraint("frame_id", "tool"),
        CheckConstraint(
            "status IN ('pending', 'ok', 'no_face', 'multiple_faces', 'error')",
            name="prediction_status",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    frame_id: str = Field(foreign_key="frame.id")
    tool: str
    model: str
    status: str = "pending"
    predicted_emotion: str | None = None
    original_scores: dict[str, float] | None = Field(default=None, sa_type=JSON)
    inference_ms: float | None = None
    face_count: int | None = None
    input_transforms: list[str] = Field(default_factory=list, sa_type=JSON)
    processed_at: datetime | None = None
    error_detail: str | None = None
    timings: dict[str, float] | None = Field(default=None, sa_type=JSON)
    regions: list[dict] | None = Field(default=None, sa_type=JSON)


class WorkerPreparation(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="study_session.id", index=True)
    tool: str
    status: str
    setup_ms: float | None = None
    warmup_ms: float | None = None
    detail: str | None = None
    recorded_at: datetime = Field(default_factory=utc_now)


class SelfReport(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("presentation_id"),)

    id: int | None = Field(default=None, primary_key=True)
    presentation_id: int = Field(foreign_key="presentation.id")
    submitted_at: datetime = Field(default_factory=utc_now)
    responses: dict[str, float] = Field(default_factory=dict, sa_type=JSON)
