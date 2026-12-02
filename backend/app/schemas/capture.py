from datetime import datetime
from typing import Annotated, Literal

from pydantic import UUID4, BaseModel, ConfigDict, Field, StrictBool, StringConstraints


Gender = Literal["Femenino", "Masculino", "No binario", "Otro", "Prefiero no responder"]

class SessionCreate(BaseModel):
    code: Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True,
                                           pattern=r"^[A-Za-z0-9_-]{3,32}$")]
    consent: StrictBool
    consent_version: Literal["piloto-2026-11-16", "piloto-2026-11-16-r2", "piloto-2026-11-28"]
    registration_id: UUID4 | None = None


class RegistrationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    age: Annotated[int, Field(strict=True, ge=1, le=130)]
    gender: Gender | None = None
    consent: StrictBool
    consent_version: Literal["piloto-2026-11-28-r2"]
    registration_id: UUID4


class SessionRead(BaseModel):
    id: int
    started_at: datetime
    ended_at: datetime | None = None


class RegistrationRead(SessionRead):
    code: str
    age: int | None
    gender: Gender | None


class SessionFinish(BaseModel):
    skipped_samples: int = Field(ge=0, le=1_000_000)
    unconfirmed_samples: int = Field(ge=0, le=1_000_000)
    selected_samples: int | None = Field(default=None, ge=0, le=1_000_000)
    sent_samples: int | None = Field(default=None, ge=0, le=1_000_000)
    received_samples: int | None = Field(default=None, ge=0, le=1_000_000)
    complete_pairs: int | None = Field(default=None, ge=0, le=1_000_000)


class WorkerReadiness(BaseModel):
    tool: str
    status: Literal["uninitialized", "loading", "ready", "processing", "error"]
    setup_ms: float | None = None
    detail: str | None = None
    warmup_ms: float | None = None


class FaceRegion(BaseModel):
    box: tuple[float, float, float, float]
    crop: tuple[float, float, float, float] | None = None
    score: float


class PredictionRead(BaseModel):
    tool: str
    model: str
    status: str
    face_count: int | None
    predicted_emotion: str | None
    original_scores: dict[str, float] | None
    inference_ms: float | None
    timings: dict[str, float] | None
    input_transforms: list[str]
    error_detail: str | None
    regions: list[FaceRegion] | None = None


class FrameRead(BaseModel):
    frame_id: str
    session_id: int
    presentation_id: int | None
    captured_at: datetime
    sha256: str
    width: int | None
    height: int | None
    status: str
    capture_ms: float | None
    receive_ms: float | None
    sample_interval_ms: int | None = None
    persistence_ms: float | None = None
    predictions: list[PredictionRead]
