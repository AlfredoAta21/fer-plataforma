from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4


@dataclass(frozen=True)
class SharedFrame:
    frame_id: str
    captured_at: str
    sha256: str
    original: bytes

    @classmethod
    def load(
        cls, path: Path, *, frame_id: str, captured_at: str, expected_sha256: str | None = None
    ) -> "SharedFrame":
        return cls.from_bytes(path.read_bytes(), frame_id=frame_id, captured_at=captured_at,
                              expected_sha256=expected_sha256)

    @classmethod
    def from_bytes(cls, original: bytes, *, frame_id: str, captured_at: str,
                   expected_sha256: str | None = None) -> "SharedFrame":
        fingerprint = sha256(original).hexdigest()
        if expected_sha256 is not None and fingerprint != expected_sha256:
            raise ValueError(f"SHA-256 diferente para el fotograma {frame_id}")
        if datetime.fromisoformat(captured_at).utcoffset() is None:
            raise ValueError("El timestamp del fotograma debe incluir una zona horaria")
        return cls(frame_id, captured_at, fingerprint, original)

    @staticmethod
    def new_id() -> str:
        return str(uuid4())
