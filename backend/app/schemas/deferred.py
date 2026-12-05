from datetime import datetime
from typing import Annotated, Literal

from pydantic import UUID4, BaseModel, Field, StrictBool, model_validator

CaptureSource = Literal["webcam", "synthetic"]


class DiagnosticConsent(BaseModel):
    consent: StrictBool
    source: CaptureSource = "synthetic"


Count = Annotated[int, Field(strict=True, ge=0, le=2_147_483_647)]
Sequence = Annotated[int, Field(strict=True, gt=0, le=2_147_483_647)]


class OmittedOpportunity(BaseModel):
    sequence: Sequence
    reason: Literal["timer_delay", "busy", "no_video"]


class CaptureFailure(BaseModel):
    sequence: Sequence
    frame_id: UUID4
    error: Annotated[str, Field(min_length=1, max_length=300)]


class CaptureCounts(BaseModel):
    opportunities: Count
    selected: Count
    sent: Count
    confirmed: Count
    skipped: Count
    errors: Count
    omissions: Annotated[list[OmittedOpportunity], Field(max_length=600)] | None = None
    failures: Annotated[list[CaptureFailure], Field(max_length=600)] | None = None
    stop_reason: Literal["camera_disconnected", "page_hidden", "page_closed", "playback_interrupted"] | None = None

    @model_validator(mode="after")
    def check_totals(self):
        if (self.opportunities != self.selected + self.skipped or not self.confirmed <= self.sent <= self.selected
                or self.confirmed + self.errors != self.selected):
            raise ValueError("Los contadores de captura no son coherentes")
        if (self.omissions is not None and len(self.omissions) != self.skipped
                or self.failures is not None and len(self.failures) != self.errors):
            raise ValueError("Los detalles no coinciden con los contadores de omisiones y fallos")
        sequences = [item.sequence for item in [*(self.omissions or []), *(self.failures or [])]]
        if len(set(sequences)) != len(sequences) or any(sequence > self.opportunities for sequence in sequences):
            raise ValueError("Las oportunidades informadas deben ser únicas y pertenecer a la sesión")
        return self


class DeferredCaptureRead(BaseModel):
    session_id: int
    source: CaptureSource
    status: Literal["open", "finished", "interrupted"]
    started_at: datetime
    ended_at: datetime | None
    stored: int
    last_sequence: int
    gaps_through_last_sequence: int
    bytes_total: int
    client_counts: CaptureCounts | None


class DeferredFrameRead(BaseModel):
    frame_id: str
    session_id: int
    source: CaptureSource
    presentation_id: int | None
    sequence: int
    captured_at: datetime
    stimulus_ms: float | None
    sample_interval_ms: int
    observed_interval_ms: float | None
    relative_path: str
    sha256: str
    width: int
    height: int
    size_bytes: int
    storage_ms: float
    storage_status: Literal["stored"]
    processing_status: Literal["pending"]
