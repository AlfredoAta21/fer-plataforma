from datetime import datetime

from sqlmodel import Field, SQLModel

from backend.app.models.deferred import DEFERRED_TABLE

PLAYBACK_CONSENT = "piloto-audiovisual-almacenamiento-local-v1"


class StimulusPlayback(SQLModel, table=True):
    __tablename__ = "stimulus_playback"
    __table_args__ = DEFERRED_TABLE

    session_id: int = Field(primary_key=True, foreign_key="deferred_capture.session_id")
    presentation_id: int = Field(unique=True, foreign_key="presentation.id")
    attempt_id: str
    consented_at: datetime
    consent_version: str
    duration_ms: float
    stimulus_sha256: str
    ended_ms: float | None = None
