from hashlib import sha256
from pathlib import Path

import pytest

from backend.app.services.frames import SharedFrame

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic-face.png"
CAPTURED_AT = "2026-11-15T12:00:00+00:00"


def test_workers_load_identical_bytes():
    frame_id = SharedFrame.new_id()
    fingerprint = sha256(FIXTURE.read_bytes()).hexdigest()
    first = SharedFrame.load(FIXTURE, frame_id=frame_id, captured_at=CAPTURED_AT)
    second = SharedFrame.load(
        FIXTURE, frame_id=frame_id, captured_at=CAPTURED_AT, expected_sha256=fingerprint
    )
    assert first == second
    assert first.sha256 == fingerprint


def test_worker_rejects_changed_bytes(tmp_path):
    changed = tmp_path / "changed.png"
    changed.write_bytes(FIXTURE.read_bytes() + b"extra byte")
    with pytest.raises(ValueError, match="SHA-256 diferente"):
        SharedFrame.load(
            changed, frame_id=SharedFrame.new_id(), captured_at=CAPTURED_AT,
            expected_sha256=sha256(FIXTURE.read_bytes()).hexdigest(),
        )
